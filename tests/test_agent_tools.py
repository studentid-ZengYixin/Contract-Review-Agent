"""Agent 工具层单元测试（pytest，零费用、不联网）

覆盖：8 个工具的 Schema / 单个工具行为 / 自动补依赖 / 未知 rule_id / 分批合并去重 /
质量自检阈值 / save_report 前置条件 / 检测器白名单、路径检查、循环上限。
"""
from agent_fakes import FakeBrain, risk

from app.agent.tools import TOOL_SCHEMAS, ToolBox, execute_tool, tool_names
from app.services.detector import RuntimeDetector, guard
from app.services.rules import filter_applicable_rules, load_rules

EXPECTED_TOOLS = {
    "read_contract", "classify_contract", "list_rules", "split_clauses",
    "extract_terms", "review_risks", "check_quality", "save_report",
}


def _contract(tmp_path, name: str = "劳动合同.txt") -> str:
    p = tmp_path / name
    p.write_text(
        "劳动合同\n第一条 合同期限\n本合同期限为一年。\n第二条 劳动报酬\n月工资 8000 元。\n"
        "第三条 违约责任\n违约金 100 万元。\n",
        encoding="utf-8",
    )
    return str(p)


def _box(brain: FakeBrain | None = None):
    brain = brain or FakeBrain()
    return ToolBox(brain.chains()), brain


# ---------------------------------------------------------------------------
# Schema 与检测器
# ---------------------------------------------------------------------------
def test_tool_schemas():
    assert set(tool_names()) == EXPECTED_TOOLS and len(TOOL_SCHEMAS) == 8
    for schema in TOOL_SCHEMAS:
        assert schema["type"] == "function"
        fn = schema["function"]
        assert fn["name"] and fn["description"]
        params = fn["parameters"]
        assert params["type"] == "object" and isinstance(params["properties"], dict)
        assert set(params.get("required", [])) <= set(params["properties"])


def test_detector_allows_agent_tools():
    for name in EXPECTED_TOOLS:
        dec = RuntimeDetector().intercept(name, {})
        assert dec.allow, f"白名单工具 {name} 被误拦：{dec.reason}"


def test_detector_blocks_dangerous_read_contract():
    d = RuntimeDetector()
    for p in ["/etc/passwd", "C:\\Windows\\System32\\config\\SAM", "/root/.ssh/id_rsa", ".env"]:
        dec = d.intercept("read_contract", {"path": p})
        assert not dec.allow and dec.action == "block", f"越界路径未拦截: {p}"
    assert d.intercept("read_contract", {"path": "samples/买卖合同.txt"}).allow


def test_loop_limit_review_risks_relaxed():
    """review_risks 分批审查：连续 8 次放行，第 9 次才拦；其他工具仍按默认 5 次"""
    d = RuntimeDetector()
    for i in range(8):
        assert d.intercept("review_risks", {"rule_ids": ["R025"]}).allow, f"第 {i + 1} 次被误拦"
    dec = d.intercept("review_risks", {"rule_ids": ["R025"]})
    assert not dec.allow and dec.action == "block_and_alert"

    d2 = RuntimeDetector()
    for _ in range(5):
        assert d2.intercept("list_rules", {}).allow
    assert not d2.intercept("list_rules", {}).allow


def test_guard_entry_for_agent_tools():
    assert guard("read_contract", {"path": "/etc/passwd"})[0] is False
    assert guard("review_risks", {"rule_ids": ["R001"]})[0] is True


# ---------------------------------------------------------------------------
# 读取 / 分类 / 规则列表
# ---------------------------------------------------------------------------
def test_read_contract_only_current_task_file(tmp_path):
    a, b = _contract(tmp_path, "a.txt"), _contract(tmp_path, "b.txt")
    box, _ = _box()
    state = {"file_path": a}
    assert "拒绝读取" in execute_tool("read_contract", {"path": b}, state, box)["error"]
    assert not state.get("raw_text")  # 被拒绝后 state 不被污染

    out = execute_tool("read_contract", {}, state, box)
    assert out["chars"] == len(state["raw_text"]) and "劳动合同" in out["preview"]
    cached = execute_tool("read_contract", {"path": a}, state, box)
    assert cached["cached"] is True


def test_read_contract_bad_path_returns_error(tmp_path):
    box, _ = _box()
    out = execute_tool("read_contract", {"path": str(tmp_path / "不存在.txt")}, {"file_path": str(tmp_path / "不存在.txt")}, box)
    assert "error" in out


def test_classify_contract_and_cache(tmp_path):
    path = _contract(tmp_path)
    box, brain = _box()
    state = {"file_path": path}
    out = execute_tool("classify_contract", {}, state, box)
    assert out["contract_type"] == "劳动合同" and out["confidence"] == 0.95
    again = execute_tool("classify_contract", {}, state, box)
    assert again["cached"] is True and brain.counts["intent"] == 1  # 重复调用不再烧 token


def test_list_rules_all_and_filtered(tmp_path):
    path = _contract(tmp_path)
    box, brain = _box()
    rules = load_rules()
    state = {"file_path": path}

    all_out = execute_tool("list_rules", {"contract_type": "全部"}, state, box)
    assert all_out["count"] == len(rules) == 26 and all_out["scope"] == "全部"
    assert set(all_out["rules"][0]) == {"rule_id", "rule_name", "risk_type", "match_hint"}

    labor = execute_tool("list_rules", {"contract_type": "劳动协议"}, state, box)  # 别名归一化
    assert labor["scope"] == "劳动合同"
    assert labor["count"] == len(filter_applicable_rules(rules, "劳动合同")) == 9

    state["contract_type"] = "劳动合同"
    default = execute_tool("list_rules", {}, state, box)  # 不传类型 → 用已识别类型
    assert default["count"] == 9


# ---------------------------------------------------------------------------
# 切分 / 要素抽取
# ---------------------------------------------------------------------------
def test_split_and_extract(tmp_path):
    path = _contract(tmp_path)
    box, brain = _box()
    state = {"file_path": path}

    split = execute_tool("split_clauses", {}, state, box)
    assert split["count"] == 3 and split["clauses"][0] == {"no": "第一条", "title": "合同期限"}
    assert "content" not in split["clauses"][0]  # 只回摘要，条款全文留在 state
    assert len(state["clauses"][0]["content"]) > 0

    terms = execute_tool("extract_terms", {}, state, box)
    assert len(terms["terms"]) == 10 and terms["terms"]["amount"] == "8000 元/月"
    assert brain.counts["split"] == 1 and brain.counts["extract"] == 1


def test_extract_auto_dependencies(tmp_path):
    """模型没读合同/没拆条款就直接调 extract_terms：工具自动补齐依赖"""
    path = _contract(tmp_path)
    box, brain = _box()
    state = {"file_path": path}
    out = execute_tool("extract_terms", {}, state, box)
    assert "error" not in out and out["terms"]["parties"] == "甲公司/乙"
    assert state["raw_text"] and state["contract_type"] == "劳动合同" and len(state["clauses"]) == 3
    assert brain.counts == {"intent": 1, "plan": 0, "split": 1, "extract": 1, "review": 0}


# ---------------------------------------------------------------------------
# 风险审查
# ---------------------------------------------------------------------------
def test_review_risks_unknown_rule_id(tmp_path):
    path = _contract(tmp_path)
    box, brain = _box()
    state = {"file_path": path}
    out = execute_tool("review_risks", {"rule_ids": ["R999", "R888"]}, state, box)
    assert "未知的 rule_id" in out["error"] and "list_rules" in out["error"]
    assert "risks" not in state and brain.counts["review"] == 0  # 不调 LLM、不写脏数据


def test_review_risks_auto_dependency(tmp_path):
    """模型没拆条款就直接审查：工具自动读合同 + 分类 + 切分后再审"""
    path = _contract(tmp_path)
    box, brain = _box()
    state = {"file_path": path}
    out = execute_tool("review_risks", {"rule_ids": ["R025"]}, state, box)
    assert "error" not in out
    assert out["total"] == 1 and out["risks"][0]["risk_type"] == "社保"
    assert len(state["clauses"]) == 3 and state["reviewed"] is True
    assert brain.counts["intent"] == 1 and brain.counts["split"] == 1 and brain.counts["review"] == 1
    # legal_basis / suggestion 由命中规则 R025 回填
    assert state["risks"][0]["legal_basis"] and state["risks"][0]["suggestion"]


def test_review_risks_clause_refs_filter(tmp_path):
    path = _contract(tmp_path)
    box, brain = _box()
    state = {"file_path": path, "contract_type": "劳动合同"}
    execute_tool("split_clauses", {}, state, box)
    out = execute_tool("review_risks", {"rule_ids": ["R025"], "clause_refs": ["第二条"]}, state, box)
    assert "error" not in out and out["total"] == 1
    sent_clauses = brain.review_inputs[-1]["clauses"]
    assert "第二条" in sent_clauses and "第一条" not in sent_clauses  # 只把指定条款送去审查

    bad = execute_tool("review_risks", {"rule_ids": ["R025"], "clause_refs": ["第九条"]}, state, box)
    assert "未找到指定条款" in bad["error"] and "第二条" in bad["error"]


def test_review_risks_merge_dedupe(tmp_path):
    """分批/重做多次审查：按 (条款, 风险类型) 去重合并，保留置信度高者"""
    path = _contract(tmp_path)
    brain = FakeBrain(review_rounds=[
        [risk("第二条", "社保", 0.6), risk("第三条", "违约金", 0.6)],
        [risk("第二条", "社保", 0.9), risk("第一条", "试用期", 0.8)],
    ])
    box, _ = _box(brain)
    state = {"file_path": path, "contract_type": "劳动合同"}
    execute_tool("split_clauses", {}, state, box)

    first = execute_tool("review_risks", {"rule_ids": ["R025", "R002"]}, state, box)
    assert first["added"] == 2 and first["total"] == 2
    second = execute_tool("review_risks", {"rule_ids": ["R025", "R002"]}, state, box)
    assert second["added"] == 1 and second["total"] == 3
    conf = {(r["clause_ref"], r["risk_type"]): r["confidence"] for r in state["risks"]}
    assert conf[("第二条", "社保")] == 0.9  # 高置信度替换低置信度
    assert conf[("第三条", "违约金")] == 0.6 and conf[("第一条", "试用期")] == 0.8

    # 部分未知 rule_id：有效规则照常审，无效的在返回里明确告知
    partial = execute_tool("review_risks", {"rule_ids": ["R025", "R999"]}, state, box)
    assert partial["unknown_rule_ids"] == ["R999"] and "error" not in partial


# ---------------------------------------------------------------------------
# 质量自检 / 报告
# ---------------------------------------------------------------------------
def test_check_quality_thresholds(tmp_path):
    path = _contract(tmp_path)
    box, _ = _box()
    good_terms = {k: "有" for k in ("parties", "amount", "term", "deposit", "penalty",
                                    "maintenance", "termination", "jurisdiction", "confidentiality", "non_compete")}
    good_risks = [{"confidence": 0.8}]

    state = {"file_path": path, "clauses": [{"no": "1"}, {"no": "2"}], "terms": good_terms, "risks": good_risks}
    out = execute_tool("check_quality", {}, state, box)
    assert out["ok"] is False and any("切分条款过少" in r for r in out["reasons"])
    assert out["metrics"]["clauses"] == 2 and "切分条款过少" in state["rework_reason"]

    state = {"clauses": [{"no": str(i)} for i in range(3)], "terms": {k: "无" for k in good_terms}, "risks": good_risks}
    out = execute_tool("check_quality", {}, state, box)
    assert out["ok"] is False and any("要素缺失过多" in r for r in out["reasons"])

    state = {"clauses": [{"no": str(i)} for i in range(3)], "terms": good_terms, "risks": [{"confidence": 0.3}]}
    out = execute_tool("check_quality", {}, state, box)
    assert out["ok"] is False and any("平均置信度过低" in r for r in out["reasons"])

    state = {"clauses": [{"no": str(i)} for i in range(3)], "terms": good_terms, "risks": good_risks}
    out = execute_tool("check_quality", {}, state, box)
    assert out["ok"] is True and out["reasons"] == [] and state["rework_reason"] == ""
    assert out["metrics"]["avg_confidence"] == 0.8


def test_save_report_requires_review(tmp_path):
    path = _contract(tmp_path)
    box, _ = _box()
    state = {"file_path": path, "contract_type": "劳动合同"}
    out = execute_tool("save_report", {}, state, box)
    assert "尚未完成风险审查" in out["error"] and "report" not in state

    execute_tool("review_risks", {"rule_ids": ["R025"]}, state, box)
    done = execute_tool("save_report", {"summary": "社保未缴，建议签署前修改。"}, state, box)
    assert done["done"] is True and done["risk_count"] == 1 and done["report_chars"] > 0
    assert "合同审查报告" in state["report"] and "审查摘要：社保未缴" in state["report"]
    assert state["plan"] == {"selected_rule_ids": ["R025"], "focus_dimensions": [], "reason": "agent 自主选择"}


def test_execute_tool_unknown():
    box, _ = _box()
    assert execute_tool("drop_table", {}, {}, box) == {"error": "未知工具：drop_table"}
