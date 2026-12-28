"""Fake-LLM 端到端测试：不联网、零费用，用假模型把 8 节点 graph 全链路跑通

覆盖：正常全流程 / reflect 回灌重做后通过 / reflect 超限降级 / 出错短路 / HTTP API 全链路
做法：monkeypatch app.agent.graph 里的 get_llm 与 structured_chain，
按 Pydantic schema 返回固定 fixture，不产生任何 API 费用、不依赖 .env 里的 Key。
"""
import io

from fastapi.testclient import TestClient

from app import api
from app.agent import graph as graph_mod
from app.agent.nodes.extract import Terms
from app.agent.nodes.intent import IntentResult
from app.agent.nodes.plan import PlanResult
from app.agent.nodes.review import ReviewResult, RiskItem
from app.agent.nodes.split import Clause, SplitResult
from app.config import settings
from app.services import audit, runner
from app.services.rules import filter_applicable_rules, load_rules

CLAUSE_POOL = [
    ("第一条", "合同期限", "本合同期限为一年。"),
    ("第二条", "劳动报酬", "乙方月工资为人民币 8000 元，甲方不缴纳社会保险。"),
    ("第三条", "违约责任", "乙方违约的，应支付违约金人民币 100 万元。"),
]


def _split_result(n: int) -> SplitResult:
    return SplitResult(clauses=[Clause(no=no, title=title, content=content) for no, title, content in CLAUSE_POOL[:n]])


class FakeChain:
    """模拟 structured_chain 的返回值：只需实现 .invoke(inputs)"""

    def __init__(self, responder, schema):
        self._responder = responder
        self._schema = schema

    def invoke(self, inputs):
        return self._responder(self._schema, inputs)


def install_fake_llm(monkeypatch, split_counts=None, fail_intent=False):
    """把 build_graph 里的 get_llm / structured_chain 换成假实现。

    split_counts：每次进入 split 节点返回的条款数（用于触发 reflect 重做/降级）；
    返回 (state 计数, captured 捕获的 review 入参)。
    """
    rules = load_rules()
    labor_ids = [r["rule_id"] for r in filter_applicable_rules(rules, "劳动合同")]
    split_counts = list(split_counts or [3])
    state = {"split_calls": 0, "review_calls": 0}
    captured = {"review_inputs": []}

    def responder(schema, inputs):
        if schema is IntentResult:
            if fail_intent:
                raise RuntimeError("mock intent failure")
            return IntentResult(contract_type="劳动合同", confidence=0.95)
        if schema is PlanResult:
            return PlanResult(focus_dimensions=["违约金"], selected_rule_ids=labor_ids, reason="mock plan")
        if schema is SplitResult:
            n = split_counts[min(state["split_calls"], len(split_counts) - 1)]
            state["split_calls"] += 1
            return _split_result(n)
        if schema is Terms:
            return Terms(
                parties="甲公司/乙", amount="8000 元/月", term="一年", deposit="无",
                penalty="100 万元", maintenance="无", termination="无", jurisdiction="甲方所在地",
                confidentiality="有", non_compete="无",
            )
        if schema is ReviewResult:
            state["review_calls"] += 1
            captured["review_inputs"].append(inputs)
            return ReviewResult(risks=[RiskItem(
                clause_ref="第二条", risk_type="社保", level="high",
                clause_text="乙方月工资为人民币 8000 元，甲方不缴纳社会保险。",
                reason="未依法缴纳社会保险", legal_basis="", suggestion="", confidence=0.9,
            )])
        raise AssertionError(f"unexpected schema: {schema}")

    monkeypatch.setattr(graph_mod, "get_llm", lambda: None)
    monkeypatch.setattr(graph_mod, "structured_chain", lambda prompt, schema, llm=None: FakeChain(responder, schema))
    return state, captured


def _prepare_env(tmp_path, monkeypatch) -> str:
    db = tmp_path / "audit.db"
    monkeypatch.setattr(settings, "audit_db_path", str(db))
    audit._initialized_dbs.discard(str(db.resolve()))
    contract = tmp_path / "劳动合同.txt"
    contract.write_text(
        "劳动合同\n第一条 合同期限\n本合同期限为一年。\n第二条 劳动报酬\n月工资 8000 元。\n"
        "第三条 违约责任\n违约金 100 万元。\n",
        encoding="utf-8",
    )
    return str(contract)


def test_graph_e2e_happy_path(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    state, captured = install_fake_llm(monkeypatch)
    res = runner.run_contract(path, graph=graph_mod.build_graph())

    assert not res.get("error")
    assert res["contract_type"] == "劳动合同"
    labor_ids = [r["rule_id"] for r in filter_applicable_rules(load_rules(), "劳动合同")]
    assert res["plan"]["selected_rule_ids"] == labor_ids
    assert len(res["clauses"]) == 3
    assert res["terms"]["amount"] == "8000 元/月"
    assert len(res["risks"]) == 1
    risk = res["risks"][0]
    assert risk["risk_type"] == "社保"
    # 模型没填 legal_basis / suggestion → 用命中规则 R025 回填
    r025 = next(r for r in load_rules() if r["rule_id"] == "R025")
    assert risk["legal_basis"] == r025["legal_basis"]
    assert risk["suggestion"] == r025["suggestion"]
    assert "合同审查报告" in res["report"] and "高风险" in res["report"]
    assert res["review_attempts"] == 0
    assert state["split_calls"] == 1 and state["review_calls"] == 1
    assert isinstance(res.get("usage"), dict)

    # review 传给模型的规则已精简：不含 suggestion / applicable_types，保留 legal_basis
    review_rules = captured["review_inputs"][0]["rules"]
    assert '"suggestion"' not in review_rules
    assert '"applicable_types"' not in review_rules
    assert r025["legal_basis"] in review_rules

    # 审计 trace 完整：8 个节点耗时 + final
    events = audit.query_trace(res["trace_id"])
    nodes = {e["node_name"] for e in events if e.get("node_duration_ms") is not None}
    assert {"parse", "intent", "plan", "split", "extract", "review", "reflect", "report"} <= nodes
    assert any(e["node_name"] == "final" for e in events)


def test_graph_e2e_reflect_rework_then_pass(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    state, _ = install_fake_llm(monkeypatch, split_counts=[2, 3])
    res = runner.run_contract(path, graph=graph_mod.build_graph())

    assert not res.get("error")
    assert res["review_attempts"] == 1
    assert state["split_calls"] == 2 and state["review_calls"] == 2
    assert len(res["clauses"]) == 3
    assert "反思重做次数：1" in res["report"]


def test_graph_e2e_reflect_degrades_after_max_retry(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    state, _ = install_fake_llm(monkeypatch, split_counts=[1])
    res = runner.run_contract(path, graph=graph_mod.build_graph())

    assert not res.get("error")
    assert res["review_attempts"] == 2
    assert state["split_calls"] == 3 and state["review_calls"] == 3
    assert "反思重做次数：2" in res["report"]


def test_graph_e2e_error_short_circuit(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    state, _ = install_fake_llm(monkeypatch, fail_intent=True)
    res = runner.run_contract(path, graph=graph_mod.build_graph())

    assert "合同类型识别失败" in res.get("error", "")
    assert not res.get("report")
    assert state["split_calls"] == 0 and state["review_calls"] == 0  # 出错后后续节点短路


def test_api_e2e_with_fake_llm(tmp_path, monkeypatch):
    _prepare_env(tmp_path, monkeypatch)
    install_fake_llm(monkeypatch)
    monkeypatch.setattr(api, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(settings, "api_key", "")
    monkeypatch.setattr(settings, "rate_limit_per_minute", 0)
    graph = graph_mod.build_graph()
    monkeypatch.setattr(api, "run_contract", lambda p: runner.run_contract(p, graph=graph))
    client = TestClient(api.app)

    resp = client.post("/review", files={"file": ("合同.txt", io.BytesIO("劳动合同正文".encode()), "text/plain")})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["trace_id"] and body["contract_type"] == "劳动合同"
    assert body["risks"] and body["risks"][0]["risk_type"] == "社保"
    assert "合同审查报告" in body["report"]
    assert isinstance(body.get("usage"), dict)

    detail = client.get(f"/reviews/{body['trace_id']}").json()
    assert "合同审查报告" in detail["report"]
    node_names = {e["node_name"] for e in detail["events"]}
    assert {"parse", "intent", "plan", "split", "extract", "review", "reflect", "report", "final"} <= node_names
