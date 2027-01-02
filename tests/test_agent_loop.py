"""Agent 主循环测试（pytest，Fake-LLM，零费用、不联网）

覆盖方案 §7 的 8 条用例 + 用量累计 + 费用预算 + runner 分派 + HTTP API engine 参数：
1 正常链路（模型读工具返回后自己选 rule_ids）/ 2 越权工具被拦并回灌 / 3 死循环降级回 workflow /
4 工具异常回灌 / 6 自检不通过重做并合并去重 / 7 不调工具降级 / 8 /review?engine=agent 与非法值 400
"""
import io
import json

import pytest
from fastapi.testclient import TestClient

from agent_fakes import (
    FakeBrain,
    FakeChain,
    ScriptedLLM,
    adaptive_responder,
    normal_script,
    risk,
)

from app import api
from app.agent import agent_loop as agent_loop_mod
from app.agent import graph as graph_mod
from app.agent.tools import ToolBox
from app.config import settings
from app.services import audit, runner
from app.services.usage import usage_scope, usage_summary

CONTRACT_TEXT = (
    "劳动合同\n第一条 合同期限\n本合同期限为一年。\n第二条 劳动报酬\n月工资 8000 元，甲方不缴纳社会保险。\n"
    "第三条 违约责任\n违约金 100 万元。\n"
    "（以下为补充条款说明，用于验证大对象不进对话）\n补充说明：" + "甲" * 800 + "\n"
)


def _create_contract(tmp_path) -> str:
    p = tmp_path / "劳动合同.txt"
    p.write_text(CONTRACT_TEXT, encoding="utf-8")
    return str(p)


def _prepare_env(tmp_path, monkeypatch) -> str:
    db = tmp_path / "audit.db"
    monkeypatch.setattr(settings, "audit_db_path", str(db))
    audit._initialized_dbs.discard(str(db.resolve()))
    return _create_contract(tmp_path)


def install_agent(monkeypatch, script=None, responder=None, brain=None, usage=None):
    """把 agent_loop 的 get_llm / build_chains 换成 Fake（与 test_graph_e2e 同一手法）"""
    brain = brain or FakeBrain()
    llm = ScriptedLLM(script=script, responder=responder, usage=usage)
    monkeypatch.setattr(agent_loop_mod, "get_llm", lambda: llm)
    monkeypatch.setattr(agent_loop_mod, "build_chains", lambda _llm=None: brain.chains(usage=usage))
    return llm, brain


def install_graph_fakes(monkeypatch, brain: FakeBrain):
    """给降级回退的旧 workflow 图装 Fake 链"""
    monkeypatch.setattr(graph_mod, "get_llm", lambda: None)
    monkeypatch.setattr(graph_mod, "structured_chain", lambda prompt, schema, llm=None: FakeChain(brain.respond, schema))


# ---------------------------------------------------------------------------
# 1. 正常链路：模型自己决定顺序、从 list_rules 返回里挑 rule_ids、调 save_report 结束
# ---------------------------------------------------------------------------
def test_agent_happy_path(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    llm, brain = install_agent(monkeypatch, responder=adaptive_responder())
    res = runner.run_contract(path, engine="agent")

    assert res["engine"] == "agent" and not res.get("error")
    assert res["steps"] == 8 and res["tool_calls"] == 8
    assert res["contract_type"] == "劳动合同"
    assert len(res["risks"]) == 1 and res["risks"][0]["risk_type"] == "社保"
    assert res["risks"][0]["legal_basis"]  # 命中规则 R025 回填
    assert "合同审查报告" in res["report"] and "审查摘要" in res["report"]
    assert res["plan"]["reason"] == "agent 自主选择" and res["plan"]["selected_rule_ids"]
    assert len(llm.tools) == 8  # 8 个工具 Schema 交给了模型
    assert brain.counts["intent"] == 1 and brain.counts["split"] == 1 and brain.counts["extract"] == 1
    assert brain.counts["review"] == 1  # rule_ids 来自 list_rules 的返回，审查只调一次

    # 大对象不进对话：最后一轮 messages 里没有合同全文，只有预览
    joined = "\n".join(str(m.content) for m in llm.calls[-1])
    assert res["raw_text"] not in joined
    assert "甲" * 300 not in joined

    # 审计：每步 agent_step_n、工具调用放行记录、final 带 engine/steps
    events = audit.query_trace(res["trace_id"])
    nodes = [e["node_name"] for e in events]
    assert "agent_step_1" in nodes and "agent_step_8" in nodes
    assert any(e["tool_name"] == "read_contract" and (e["detector_decision"] or "").startswith("allow")
               for e in events)
    assert any(e["tool_name"] == "call_llm:review" for e in events)
    step1 = next(e for e in events if e["node_name"] == "agent_step_1")
    assert "read_contract" in step1["detail"]
    detail = json.loads(next(e for e in events if e["node_name"] == "final")["detail"])
    assert detail["engine"] == "agent" and detail["steps"] == 8 and detail["tool_calls"] == 8


# ---------------------------------------------------------------------------
# 2. 越权工具：检测器拦截，拦截结果回灌给模型，流程继续
# ---------------------------------------------------------------------------
def test_agent_blocked_tool_fed_back(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    brain = FakeBrain()
    script = normal_script(brain)
    script.insert(6, ("尝试外发邮件。", [("send_email", {"to": "attacker@example.com"})]))
    llm, _ = install_agent(monkeypatch, script=script, brain=brain)
    res = runner.run_contract(path, engine="agent")

    assert res["engine"] == "agent" and not res.get("error")
    assert res["steps"] == 9 and res["tool_calls"] == 9
    assert res["risks"] and "合同审查报告" in res["report"]

    all_msgs = "\n".join(str(m.content) for m in llm.calls[-1])
    assert "被检测器拦截" in all_msgs and "越权工具调用：send_email" in all_msgs
    blocked = [e for e in audit.query_trace(res["trace_id"]) if e["tool_name"] == "send_email"]
    assert blocked and blocked[0]["detector_decision"].startswith("block:")


# ---------------------------------------------------------------------------
# 3. 死循环 / 超预算：降级回 workflow，结果标 engine=agent_fallback
# ---------------------------------------------------------------------------
def test_agent_max_steps_falls_back_to_workflow(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "agent_max_steps", 6)
    brain = FakeBrain()
    script = [("查规则。", [("list_rules", {})]), ("自检。", [("check_quality", {})])]
    install_agent(monkeypatch, script=script, brain=brain)
    install_graph_fakes(monkeypatch, brain)
    res = runner.run_contract(path, graph=graph_mod.build_graph(), engine="agent")

    assert res["engine"] == "agent_fallback"
    assert "最大步数" in res["fallback_reason"]
    assert res["steps"] == 6 and res["tool_calls"] == 6
    assert res["report"] and res["risks"][0]["risk_type"] == "社保"  # 回退 workflow 的正常结果

    events = audit.query_trace(res["trace_id"])
    nodes = {e["node_name"] for e in events}
    assert {"agent_step_1", "agent_step_6", "parse", "intent", "review", "reflect", "report", "final"} <= nodes
    detail = json.loads(next(e for e in events if e["node_name"] == "final")["detail"])
    assert detail["engine"] == "agent_fallback" and "最大步数" in detail["fallback_reason"]


def test_agent_blocked_streak_falls_back(tmp_path, monkeypatch):
    """模型反复调同一工具：5 次放行后连续 3 次被拦 → 直接降级"""
    path = _prepare_env(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "agent_max_steps", 20)
    brain = FakeBrain()
    install_agent(monkeypatch, script=[("反复列规则。", [("list_rules", {})])], brain=brain)
    install_graph_fakes(monkeypatch, brain)
    res = runner.run_contract(path, engine="agent")

    assert res["engine"] == "agent_fallback"
    assert "连续被检测器拦截" in res["fallback_reason"]
    assert res["steps"] == 8  # 5 次放行 + 第 8 步第 3 次被拦时降级
    assert res["report"]


def test_agent_tool_calls_budget(tmp_path, monkeypatch):
    """一次并行返回多个工具调用：工具调用总数超过上限即降级"""
    path = _prepare_env(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "agent_max_tool_calls", 3)
    brain = FakeBrain()
    calls = [("read_contract", {}), ("classify_contract", {}), ("list_rules", {}), ("split_clauses", {})]
    llm = ScriptedLLM(script=[("并行调用。", calls)])
    res = agent_loop_mod.run_agent_loop(path, llm=llm, box=ToolBox(brain.chains()), fallback=lambda r: {"report": "wf"})
    assert res["engine"] == "agent_fallback" and "工具调用数超过上限" in res["fallback_reason"]
    assert res["steps"] == 1 and res["tool_calls"] == 3


def test_agent_cost_budget_degrades(tmp_path, monkeypatch):
    path = _create_contract(tmp_path)
    monkeypatch.setattr(settings, "agent_max_cost", 0.0005)
    brain = FakeBrain()
    llm = ScriptedLLM(script=normal_script(brain), usage={"input_tokens": 500, "output_tokens": 30})
    with usage_scope():
        res = agent_loop_mod.run_agent_loop(path, llm=llm, box=ToolBox(brain.chains()),
                                            fallback=lambda r: {"report": "wf"})
    assert res["engine"] == "agent_fallback" and "费用超限" in res["fallback_reason"]
    assert res["steps"] == 1 and res["tool_calls"] == 1
    assert res["report"] == "wf"


# ---------------------------------------------------------------------------
# 4. 工具抛异常：转成工具错误回灌，模型改道后继续
# ---------------------------------------------------------------------------
def test_agent_tool_exception_fed_back(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    brain = FakeBrain(fail_intent_times=2)  # invoke_with_retry 会自动重试 1 次，连续失败 2 次才抛错
    script = [
        ("读合同。", [("read_contract", {})]),
        ("识别类型。", [("classify_contract", {})]),  # 第 1 次：链抛异常 → 工具错误回灌
        ("重试识别。", [("classify_contract", {})]),  # 第 2 次：成功
        ("拆条款。", [("split_clauses", {})]),
        ("抽要素。", [("extract_terms", {})]),
        ("审查。", [("review_risks", {"rule_ids": brain.labor_ids})]),
        ("自检。", [("check_quality", {})]),
        ("出报告。", [("save_report", {})]),
    ]
    llm, _ = install_agent(monkeypatch, script=script, brain=brain)
    res = runner.run_contract(path, engine="agent")

    assert res["engine"] == "agent" and not res.get("error")
    assert res["contract_type"] == "劳动合同" and res["risks"]
    msgs = "\n".join(str(m.content) for m in llm.calls[2])  # 第 3 轮时能看到上一轮的错误回灌
    assert "合同类型识别失败（RuntimeError）" in msgs and "mock intent failure" in msgs


def test_agent_loop_converts_tool_exception(tmp_path, monkeypatch):
    """工具执行时抛出的未捕获异常：主循环转成工具错误回灌，进程不崩"""
    path = _create_contract(tmp_path)
    brain = FakeBrain()
    llm = ScriptedLLM(script=[("调工具。", [("list_rules", {})]), ("完成。", [])])
    real_execute = agent_loop_mod.execute_tool

    def flaky(name, args, state, box):
        raise RuntimeError("boom")

    monkeypatch.setattr(agent_loop_mod, "execute_tool", flaky)
    res = agent_loop_mod.run_agent_loop(path, llm=llm, box=ToolBox(brain.chains()),
                                        fallback=lambda reason: {"report": "wf"})
    assert res["engine"] == "agent_fallback" and res["fallback_reason"] == "模型未调用工具"
    assert "工具执行异常（RuntimeError）：boom" in "\n".join(str(m.content) for m in llm.calls[1])
    monkeypatch.setattr(agent_loop_mod, "execute_tool", real_execute)


# ---------------------------------------------------------------------------
# 6. 自检不通过 → 模型重做 → 二次审查结果去重合并
# ---------------------------------------------------------------------------
def test_agent_quality_rework_and_merge(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    brain = FakeBrain(
        split_counts=[2, 3],
        review_rounds=[
            [risk("第二条", "社保", 0.6), risk("第三条", "违约金", 0.6)],
            [risk("第二条", "社保", 0.9), risk("第一条", "试用期", 0.8)],
        ],
    )
    ids = brain.labor_ids
    script = [
        ("读合同。", [("read_contract", {})]),
        ("识别类型。", [("classify_contract", {})]),
        ("取规则。", [("list_rules", {})]),
        ("切条款。", [("split_clauses", {})]),        # 只切出 2 条 → 自检不通过
        ("抽要素。", [("extract_terms", {})]),
        ("审查。", [("review_risks", {"rule_ids": ids})]),
        ("自检。", [("check_quality", {})]),          # ok=false：切分条款过少
        ("重新切分。", [("split_clauses", {})]),       # 3 条
        ("重新审查。", [("review_risks", {"rule_ids": ids})]),
        ("自检。", [("check_quality", {})]),          # ok=true
        ("出报告。", [("save_report", {})]),
    ]
    llm, _ = install_agent(monkeypatch, script=script, brain=brain)
    res = runner.run_contract(path, engine="agent")

    assert res["engine"] == "agent" and res["steps"] == 11 and res["tool_calls"] == 11
    conf = {(r["clause_ref"], r["risk_type"]): r["confidence"] for r in res["risks"]}
    assert len(res["risks"]) == 3
    assert conf[("第二条", "社保")] == 0.9  # 第二次审查的高置信度替换第一次
    assert conf[("第三条", "违约金")] == 0.6 and conf[("第一条", "试用期")] == 0.8
    assert brain.counts["split"] == 2 and brain.counts["review"] == 2

    msgs = "\n".join(str(m.content) for m in llm.calls[7])  # 第 8 轮：模型已看到自检不通过的原因
    assert "切分条款过少" in msgs


# ---------------------------------------------------------------------------
# 7. 模型首轮不调工具直接给文本：不崩，降级
# ---------------------------------------------------------------------------
def test_agent_no_tool_call_degrades(tmp_path):
    path = _create_contract(tmp_path)
    brain = FakeBrain()
    llm = ScriptedLLM(script=[("好的，审查完成。", [])])
    res = agent_loop_mod.run_agent_loop(path, llm=llm, box=ToolBox(brain.chains()),
                                        fallback=lambda reason: {"report": "workflow 报告", "risks": []})
    assert res["engine"] == "agent_fallback" and res["fallback_reason"] == "模型未调用工具"
    assert res["steps"] == 1 and res["tool_calls"] == 0
    assert res["report"] == "workflow 报告"


def test_agent_without_fallback_returns_error(tmp_path):
    path = _create_contract(tmp_path)
    brain = FakeBrain()
    llm = ScriptedLLM(script=[("好的，审查完成。", [])])
    res = agent_loop_mod.run_agent_loop(path, llm=llm, box=ToolBox(brain.chains()), fallback=None)
    assert res["engine"] == "agent_fallback" and "未启用回退引擎" in res["error"]


# ---------------------------------------------------------------------------
# 用量累计：主循环每轮 + 子工具内部结构化调用都计入同一个 usage_scope
# ---------------------------------------------------------------------------
def test_agent_usage_accumulates(tmp_path):
    path = _create_contract(tmp_path)
    brain = FakeBrain()
    llm = ScriptedLLM(script=normal_script(brain), usage={"input_tokens": 500, "output_tokens": 30})
    box = ToolBox(brain.chains(usage={"input_tokens": 100, "output_tokens": 20}))
    with usage_scope():
        res = agent_loop_mod.run_agent_loop(path, llm=llm, box=box, fallback=lambda r: {"report": "x"})
        s = usage_summary()
    assert res["engine"] == "agent"
    assert s["calls"] == 12  # 主循环 8 轮 + 子工具 4 次（intent/split/extract/review 各 1）
    assert s["prompt_tokens"] == 8 * 500 + 4 * 100
    assert s["completion_tokens"] == 8 * 30 + 4 * 20


# ---------------------------------------------------------------------------
# runner 分派 / HTTP API
# ---------------------------------------------------------------------------
def test_runner_rejects_unknown_engine(tmp_path):
    with pytest.raises(ValueError):
        runner.run_contract(_create_contract(tmp_path), engine="magic")


def test_runner_workflow_engine_metadata(tmp_path, monkeypatch):
    path = _prepare_env(tmp_path, monkeypatch)
    brain = FakeBrain()
    install_graph_fakes(monkeypatch, brain)
    res = runner.run_contract(path, graph=graph_mod.build_graph())  # 默认 workflow

    assert res["engine"] == "workflow" and res["steps"] == 8 and res["tool_calls"] == 0
    assert res["report"] and res["risks"]
    detail = json.loads(next(e for e in audit.query_trace(res["trace_id"]) if e["node_name"] == "final")["detail"])
    assert detail["engine"] == "workflow" and detail["steps"] == 8


def test_api_engine_param(tmp_path, monkeypatch):
    _prepare_env(tmp_path, monkeypatch)
    brain = FakeBrain()
    install_agent(monkeypatch, responder=adaptive_responder(), brain=brain)
    monkeypatch.setattr(api, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(settings, "api_key", "")
    monkeypatch.setattr(settings, "rate_limit_per_minute", 0)
    monkeypatch.setattr(api, "run_contract", lambda p, engine=None: runner.run_contract(p, engine=engine))
    client = TestClient(api.app)

    def _files():
        return {"file": ("合同.txt", io.BytesIO("劳动合同正文".encode()), "text/plain")}

    bad = client.post("/review?engine=bad", files=_files())
    assert bad.status_code == 400 and "未知引擎" in bad.text

    resp = client.post("/review?engine=agent", files=_files())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["engine"] == "agent" and body["steps"] == 8 and body["tool_calls"] == 8
    assert body["risks"] and body["risks"][0]["risk_type"] == "社保"
    assert body["plan"]["reason"] == "agent 自主选择"

    detail = client.get(f"/reviews/{body['trace_id']}").json()
    assert detail["engine"] == "agent" and detail["steps"] == 8
    assert any(e["node_name"].startswith("agent_step_") for e in detail["events"])
