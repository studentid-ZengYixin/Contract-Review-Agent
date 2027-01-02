"""Agent 测试用 Fake（零费用、不联网）：脚本化主模型 + Fake 结构化链

- ScriptedLLM：模拟 bind_tools 后的聊天模型，每轮按脚本/回调返回 AIMessage（可带 tool_calls 与 usage）
- FakeBrain：模拟 4 条结构化链（intent/split/extract/review/plan）的固定返回，可配置失败次数与多轮返回
- FakeChain：模拟 structured_chain 的 .invoke(inputs)，可选上报 usage（验证主循环 + 子工具累计）
"""
import json
from types import SimpleNamespace

from langchain_core.messages import AIMessage, ToolMessage

from app.agent.nodes.extract import Terms
from app.agent.nodes.intent import IntentResult
from app.agent.nodes.plan import PlanResult
from app.agent.nodes.review import ReviewResult, RiskItem
from app.agent.nodes.split import Clause, SplitResult
from app.services.rules import filter_applicable_rules, load_rules
from app.services.usage import record_usage

CLAUSE_POOL = [
    ("第一条", "合同期限", "本合同期限为一年。"),
    ("第二条", "劳动报酬", "乙方月工资为人民币 8000 元，甲方不缴纳社会保险。"),
    ("第三条", "违约责任", "乙方违约的，应支付违约金人民币 100 万元。"),
]


def ai(content: str = "", calls: list | None = None, usage: dict | None = None) -> AIMessage:
    """构造一条 AIMessage：calls = [(工具名, 参数字典), ...]"""
    tool_calls = [
        {"name": name, "args": args, "id": f"call_{i}", "type": "tool_call"}
        for i, (name, args) in enumerate(calls or [])
    ]
    kwargs = {"content": content, "tool_calls": tool_calls}
    if usage:
        kwargs["usage_metadata"] = {
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
            "total_tokens": usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
        }
    return AIMessage(**kwargs)


class ScriptedLLM:
    """脚本化主模型：script = [(content, [(工具名, 参数), ...]), ...]，用完后重复最后一条；也支持 responder 回调"""

    def __init__(self, script=None, responder=None, usage: dict | None = None):
        self.script = list(script or [])
        self.responder = responder
        self.usage = usage
        self.calls: list[list] = []  # 每轮收到的 messages 快照
        self.tools = None

    def bind_tools(self, tools):
        self.tools = tools
        return self

    def invoke(self, messages):
        self.calls.append(list(messages))
        step = len(self.calls)
        if self.responder is not None:
            msg = self.responder(step, messages)
            if self.usage and getattr(msg, "usage_metadata", None) is None:
                msg = ai(getattr(msg, "content", ""),
                         [(c["name"], c["args"]) for c in getattr(msg, "tool_calls", []) or []],
                         usage=self.usage)
            return msg
        content, calls = self.script[min(step - 1, len(self.script) - 1)]
        return ai(content, calls, usage=self.usage)


class FakeChain:
    """模拟 structured_chain：.invoke(inputs) → 固定 fixture"""

    def __init__(self, responder, schema, usage: dict | None = None):
        self.responder = responder
        self.schema = schema
        self.usage = usage

    def invoke(self, inputs):
        if self.usage:
            record_usage(SimpleNamespace(usage_metadata={
                "input_tokens": self.usage.get("input_tokens", 0),
                "output_tokens": self.usage.get("output_tokens", 0),
            }))
        return self.responder(self.schema, inputs)


def risk(clause_ref: str, risk_type: str, confidence: float = 0.9, level: str = "high") -> RiskItem:
    return RiskItem(
        clause_ref=clause_ref, risk_type=risk_type, level=level,
        clause_text="乙方月工资为人民币 8000 元，甲方不缴纳社会保险。",
        reason=f"mock 风险：{risk_type}", legal_basis="", suggestion="", confidence=confidence,
    )


class FakeBrain:
    """Fake 结构化链的应答器（同 test_graph_e2e 的 responder，多了多轮配置与调用计数）"""

    def __init__(self, split_counts=None, review_rounds=None, fail_intent_times: int = 0, fail_review_times: int = 0):
        self.rules = load_rules()
        self.labor_ids = [r["rule_id"] for r in filter_applicable_rules(self.rules, "劳动合同")]
        self.split_counts = list(split_counts or [3])
        self.review_rounds = review_rounds or [[risk("第二条", "社保", 0.9)]]
        self.fail_intent_times = fail_intent_times
        self.fail_review_times = fail_review_times
        self.counts = {"intent": 0, "plan": 0, "split": 0, "extract": 0, "review": 0}
        self.review_inputs: list[dict] = []

    def respond(self, schema, inputs):
        if schema is IntentResult:
            self.counts["intent"] += 1
            if self.counts["intent"] <= self.fail_intent_times:
                raise RuntimeError("mock intent failure")
            return IntentResult(contract_type="劳动合同", confidence=0.95)
        if schema is PlanResult:
            self.counts["plan"] += 1
            return PlanResult(focus_dimensions=["违约金"], selected_rule_ids=self.labor_ids, reason="mock plan")
        if schema is SplitResult:
            n = self.split_counts[min(self.counts["split"], len(self.split_counts) - 1)]
            self.counts["split"] += 1
            return SplitResult(clauses=[Clause(no=no, title=title, content=content)
                                        for no, title, content in CLAUSE_POOL[:n]])
        if schema is Terms:
            self.counts["extract"] += 1
            return Terms(
                parties="甲公司/乙", amount="8000 元/月", term="一年", deposit="无",
                penalty="100 万元", maintenance="无", termination="无", jurisdiction="甲方所在地",
                confidentiality="有", non_compete="无",
            )
        if schema is ReviewResult:
            idx = self.counts["review"]
            self.counts["review"] += 1
            self.review_inputs.append(inputs)
            if idx < self.fail_review_times:
                raise ValueError("mock review parse failure")
            items = self.review_rounds[min(idx, len(self.review_rounds) - 1)]
            return ReviewResult(risks=list(items))
        raise AssertionError(f"unexpected schema: {schema}")

    def chains(self, usage: dict | None = None) -> dict:
        return {
            "intent": FakeChain(self.respond, IntentResult, usage),
            "split": FakeChain(self.respond, SplitResult, usage),
            "extract": FakeChain(self.respond, Terms, usage),
            "review": FakeChain(self.respond, ReviewResult, usage),
        }


def last_tool_result(messages) -> dict:
    """取最近一条 ToolMessage 的 JSON（模拟模型读取工具返回）"""
    for m in reversed(messages):
        if isinstance(m, ToolMessage):
            try:
                data = json.loads(m.content)
                return data if isinstance(data, dict) else {}
            except (ValueError, TypeError):
                return {}
    return {}


def adaptive_responder(save_summary: str = "共发现风险点，建议签署前修改。"):
    """按工具返回动态决策的“模型”：先 list_rules，再从返回里挑 rule_ids 调 review_risks；自检不通过就重做"""

    def respond(step: int, messages) -> AIMessage:
        last = last_tool_result(messages)
        if step == 1:
            return ai("先读合同。", [("read_contract", {})])
        if step == 2:
            return ai("识别类型。", [("classify_contract", {})])
        if step == 3:
            return ai("取适用规则。", [("list_rules", {})])
        if step == 4:
            return ai("拆条款。", [("split_clauses", {})])
        if step == 5:
            return ai("抽要素。", [("extract_terms", {})])
        if step == 6:
            ids = [r["rule_id"] for r in last.get("rules", [])]  # 从 list_rules 的返回里选规则
            return ai("按规则审查。", [("review_risks", {"rule_ids": ids})])
        if step == 7:
            return ai("自检。", [("check_quality", {})])
        if step == 8:
            return ai("出报告。", [("save_report", {"summary": save_summary})])
        return ai("完成。", [])

    return respond


def normal_script(brain: FakeBrain, summary: str = "共发现风险点，建议签署前修改。") -> list:
    """标准 8 步脚本（不依赖工具返回的静态版）"""
    return [
        ("先读合同。", [("read_contract", {})]),
        ("识别类型。", [("classify_contract", {})]),
        ("取适用规则。", [("list_rules", {})]),
        ("拆条款。", [("split_clauses", {})]),
        ("抽要素。", [("extract_terms", {})]),
        ("按规则审查。", [("review_risks", {"rule_ids": brain.labor_ids})]),
        ("自检。", [("check_quality", {})]),
        ("出报告。", [("save_report", {"summary": summary})]),
    ]
