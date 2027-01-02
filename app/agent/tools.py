"""Agent 工具层（v2）：把旧 8 节点能力封装成模型可自选的 8 个工具

- TOOL_SCHEMAS：给模型看的 JSON Schema（llm.bind_tools）
- ToolBox：持有 4 条结构化 LLM 链（intent / split / extract / review）与规则库，测试可注入 Fake 链
- execute_tool(name, args, state, box)：执行工具，结果写回 state，只把精简摘要返回给模型

三条设计：
1. 大对象只进 state 不进对话：合同全文 / 条款全文 / 完整风险列表都留在 state，工具只回摘要
   （字数、条款标题、风险条数与类型），避免每轮重发全文导致 token 翻倍。
2. 工具内部自动补依赖：模型忘了先读合同/拆条款就调下游工具，工具自己先补上，不靠模型猜。
3. 业务逻辑复用旧节点：parse_node / intent_node / split_node / extract_node / review_node /
   report_node 原样调用（节点内部的 guard、批次切分、类型收敛、规则回填、去重全部保留）。
"""
import json
import os
import re

from app.agent.nodes.extract import EXTRACT_PROMPT, Terms, extract_node
from app.agent.nodes.intent import INTENT_PROMPT, IntentResult, intent_node
from app.agent.nodes.parse import parse_node
from app.agent.nodes.reflect import quality_check
from app.agent.nodes.report import report_node
from app.agent.nodes.review import (
    REVIEW_PROMPT,
    ReviewResult,
    _norm_clause_ref,
    dedupe_risks,
    review_node,
)
from app.agent.nodes.split import SPLIT_PROMPT, SplitResult, split_node
from app.llm import get_llm, structured_chain
from app.services.rules import filter_applicable_rules, load_rules, normalize_contract_type, rule_digest

PREVIEW_CHARS = 200  # read_contract 返回给模型的合同开头预览长度


# ---------------------------------------------------------------------------
# 工具 Schema（OpenAI function-calling 格式，直接传给 bind_tools）
# ---------------------------------------------------------------------------
def _fn(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
    }


TOOL_SCHEMAS = [
    _fn(
        "read_contract",
        "读取本次任务的合同文件并解析为纯文本（支持 pdf/docx/txt/md）。返回字数和开头预览；"
        "全文保存在会话状态里，不需要在对话中重复。",
        {"path": {"type": "string", "description": "合同文件路径；省略则读取本次任务指定的合同文件"}},
    ),
    _fn(
        "classify_contract",
        "识别合同类型（劳动合同/房屋租赁合同/买卖合同/服务合同/保密协议/借款合同/合伙协议/其他）。"
        "返回 contract_type 与置信度 confidence。",
    ),
    _fn(
        "list_rules",
        "列出风险规则摘要（rule_id、规则名、风险类型、命中提示）。不传 contract_type 时按已识别的合同类型返回适用规则；"
        "传 \"全部\" 返回全部规则。",
        {"contract_type": {"type": "string", "description": "合同类型，或传 \"全部\" 返回全部规则；省略则用当前已识别的类型"}},
    ),
    _fn(
        "split_clauses",
        "把合同全文切分为独立条款（序号、标题、完整内容）。返回条款数与条款标题列表，条款全文保存在会话状态里。",
    ),
    _fn(
        "extract_terms",
        "从条款中抽取 10 个关键要素（主体、金额、期限、押金、违约金、维修/履行责任、解约、管辖、保密、竞业限制）。",
    ),
    _fn(
        "review_risks",
        "按指定规则审查条款并找出风险点。rule_ids 必须来自 list_rules 的返回；可分批审查："
        "一次只传部分 rule_ids 或只传 clause_refs（条款序号）限定范围，多次调用的结果会按（条款, 风险类型）去重合并。"
        "返回新增条数、累计风险数，以及风险摘要列表（条款位置、风险类型、等级、置信度）。",
        {
            "rule_ids": {"type": "array", "items": {"type": "string"}, "description": "要启用的规则 id 列表，来自 list_rules"},
            "clause_refs": {"type": "array", "items": {"type": "string"}, "description": "可选：只审查这些条款（条款序号，如 [\"第二条\", \"第三条\"]）"},
        },
        required=["rule_ids"],
    ),
    _fn(
        "check_quality",
        "质量自检：条款数是否合理（3~50）、要素\"无\"占比是否过高（>60%）、风险平均置信度是否过低（<0.5）。"
        "返回 ok、不通过原因 reasons 与指标 metrics。ok=false 时按 reasons 重做对应步骤。",
    ),
    _fn(
        "save_report",
        "生成审查报告并结束任务（必须在 review_risks 成功之后调用）。可传一句话 summary 作为审查摘要。",
        {"summary": {"type": "string", "description": "可选：一句话审查摘要，会写入报告顶部"}},
    ),
]


# ---------------------------------------------------------------------------
# 工具依赖容器
# ---------------------------------------------------------------------------
class ToolBox:
    """工具依赖容器：4 条结构化 LLM 链 + 规则库（测试可注入 Fake 链，零费用）"""

    def __init__(self, chains: dict, rules: list | None = None):
        self.chains = chains
        self.rules = rules if rules is not None else load_rules()


def build_chains(llm=None) -> dict:
    """用同一个 LLM 构建 4 条结构化链（与 graph.build_graph 里的链同源）"""
    llm = llm or get_llm()
    return {
        "intent": structured_chain(INTENT_PROMPT, IntentResult, llm),
        "split": structured_chain(SPLIT_PROMPT, SplitResult, llm),
        "extract": structured_chain(EXTRACT_PROMPT, Terms, llm),
        "review": structured_chain(REVIEW_PROMPT, ReviewResult, llm),
    }


# ---------------------------------------------------------------------------
# 小工具函数
# ---------------------------------------------------------------------------
def _as_list(value) -> list[str]:
    """把模型可能传成字符串/列表的参数统一成去空白的字符串列表"""
    if value is None:
        return []
    if isinstance(value, str):
        return [x.strip() for x in re.split(r"[,，、;；\s]+", value) if x.strip()]
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    return [str(value).strip()]


def _same_path(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------------------
# 8 个工具实现
# ---------------------------------------------------------------------------
def _tool_read_contract(args: dict, state: dict, box: ToolBox) -> dict:
    expected = str(state.get("file_path") or "")
    path = str(args.get("path") or expected or "").strip()
    if not path:
        return {"error": "缺少 path 参数，且本次任务未指定合同文件"}
    # 兜底权留在代码：只允许读本次任务指定的那份合同，模型改路径读别的文件一律拒绝
    if expected and not _same_path(path, expected):
        return {"error": f"拒绝读取：read_contract 只能读取本次任务指定的合同文件（{expected}）"}
    if state.get("raw_text"):
        return {"chars": len(state["raw_text"]), "preview": state["raw_text"][:PREVIEW_CHARS], "cached": True}
    out = parse_node({"file_path": path})
    if out.get("error"):
        return {"error": out["error"]}
    state["file_path"] = path
    state["raw_text"] = out["raw_text"]
    return {"chars": len(state["raw_text"]), "preview": state["raw_text"][:PREVIEW_CHARS]}


def _tool_classify(args: dict, state: dict, box: ToolBox) -> dict:
    if state.get("contract_type"):
        return {"contract_type": state["contract_type"], "confidence": state.get("type_confidence"), "cached": True}
    err = _ensure_text(state, box)
    if err:
        return {"error": err}
    out = intent_node(state, box.chains["intent"])
    if out.get("error"):
        return {"error": out["error"]}
    state.update(out)
    return {"contract_type": state["contract_type"], "confidence": state.get("type_confidence")}


def _tool_list_rules(args: dict, state: dict, box: ToolBox) -> dict:
    contract_type = str(args.get("contract_type") or "").strip()
    if not contract_type:
        contract_type = str(state.get("contract_type") or "全部")
    if contract_type.lower() in ("全部", "all", "*"):
        rules = box.rules
        scope = "全部"
    else:
        rules = filter_applicable_rules(box.rules, contract_type)
        scope = normalize_contract_type(contract_type)
    return {"scope": scope, "count": len(rules), "rules": rule_digest(rules)}


def _tool_split_clauses(args: dict, state: dict, box: ToolBox) -> dict:
    err = _ensure_text(state, box)
    if err:
        return {"error": err}
    out = split_node(state, box.chains["split"])
    if out.get("error"):
        return {"error": out["error"]}
    state["clauses"] = out["clauses"]
    return {
        "count": len(state["clauses"]),
        "clauses": [{"no": c.get("no", ""), "title": c.get("title", "")} for c in state["clauses"]],
    }


def _tool_extract_terms(args: dict, state: dict, box: ToolBox) -> dict:
    err = _ensure_type(state, box)
    if err:
        return {"error": err}
    if not state.get("clauses"):
        out = _tool_split_clauses({}, state, box)  # 自动补依赖：没拆条款就先拆
        if out.get("error"):
            return {"error": out["error"]}
    out = extract_node(state, box.chains["extract"])
    if out.get("error"):
        return {"error": out["error"]}
    state["terms"] = out["terms"]
    return {"terms": state["terms"]}


def _tool_review_risks(args: dict, state: dict, box: ToolBox) -> dict:
    err = _ensure_clauses(state, box) or _ensure_type(state, box)
    if err:
        return {"error": err}

    # 1. 校验 rule_ids：必须是规则库里的 id（拒绝编造）；不传/空则默认全部适用规则
    valid_ids = {r["rule_id"] for r in box.rules}
    requested = _as_list(args.get("rule_ids"))
    unknown: list[str] = []
    if requested:
        unknown = [rid for rid in requested if rid not in valid_ids]
        selected = [rid for rid in requested if rid in valid_ids]
        if not selected:
            return {
                "error": f"未知的 rule_id：{unknown[:8]}。请先调用 list_rules 获取可用规则 id，再传入 review_risks。",
            }
    else:
        selected = [r["rule_id"] for r in filter_applicable_rules(box.rules, state.get("contract_type") or "其他")]

    # 2. clause_refs：只审指定条款（按序号归一化匹配）
    clauses = list(state["clauses"])
    refs = _as_list(args.get("clause_refs"))
    if refs:
        wanted = {_norm_clause_ref(x) for x in refs}
        filtered = [c for c in clauses if _norm_clause_ref(c.get("no", "")) in wanted]
        if not filtered:
            available = [c.get("no", "") for c in clauses]
            return {"error": f"未找到指定条款：{refs}。当前条款序号：{available}"}
        clauses = filtered

    # 3. 复用旧 review_node：临时塞 plan 让它按 selected 规则审查，批次切分/类型收敛/回填/去重全部保留
    sub_state = {**state, "clauses": clauses, "plan": {"selected_rule_ids": selected}}
    out = review_node(sub_state, box.chains["review"], box.rules)
    if out.get("error"):
        return {"error": out["error"]}

    # 4. 与已有风险按 (条款, 类型) 去重合并：多次/分批调用不会产生重复告警
    before = list(state.get("risks") or [])
    merged = dedupe_risks(before + list(out.get("risks") or []))
    state["risks"] = merged
    state["reviewed"] = True
    used = list(state.get("agent_rule_ids") or [])
    for rid in selected:
        if rid not in used:
            used.append(rid)
    state["agent_rule_ids"] = used

    summary = [
        {"clause_ref": r.get("clause_ref", ""), "risk_type": r.get("risk_type", ""),
         "level": r.get("level", ""), "confidence": r.get("confidence")}
        for r in merged
    ]
    result = {"added": len(merged) - len(before), "total": len(merged), "risks": summary}
    if unknown:
        result["unknown_rule_ids"] = unknown  # 部分无效：有效规则照常审，同时告诉模型哪些 id 被忽略
    return result


def _tool_check_quality(args: dict, state: dict, box: ToolBox) -> dict:
    ok, reasons, metrics = quality_check(
        state.get("clauses") or [], state.get("terms") or {}, state.get("risks") or []
    )
    state["rework_reason"] = "" if ok else "；".join(reasons)  # 供模型重做 split/extract 时的提示词参考
    return {"ok": ok, "reasons": reasons, "metrics": metrics}


def _tool_save_report(args: dict, state: dict, box: ToolBox) -> dict:
    if not state.get("reviewed"):
        return {"error": "尚未完成风险审查：请先调用 review_risks 审查风险，再调用 save_report 生成报告"}
    # plan 字段保留给 UI/报告复用（agent 模式下为模型自主选择）
    state["plan"] = {
        "selected_rule_ids": list(state.get("agent_rule_ids") or []),
        "focus_dimensions": [],
        "reason": "agent 自主选择",
    }
    out = report_node(state)
    if out.get("error"):
        return {"error": out["error"]}
    report = out["report"]
    summary = str(args.get("summary") or "").strip()[:500]
    if summary:
        report = report.replace("# 合同审查报告\n", f"# 合同审查报告\n\n> 审查摘要：{summary}\n", 1)
    state["report"] = report
    return {"report_chars": len(report), "risk_count": len(state.get("risks") or []), "done": True}


_TOOL_IMPL = {
    "read_contract": _tool_read_contract,
    "classify_contract": _tool_classify,
    "list_rules": _tool_list_rules,
    "split_clauses": _tool_split_clauses,
    "extract_terms": _tool_extract_terms,
    "review_risks": _tool_review_risks,
    "check_quality": _tool_check_quality,
    "save_report": _tool_save_report,
}


# ---------------------------------------------------------------------------
# 依赖补齐（确定性的事交给代码）
# ---------------------------------------------------------------------------
def _ensure_text(state: dict, box: ToolBox) -> str | None:
    """确保 state 里有合同全文；没有则自动读本次任务的合同文件"""
    if state.get("raw_text"):
        return None
    out = _tool_read_contract({}, state, box)
    return out.get("error")


def _ensure_type(state: dict, box: ToolBox) -> str | None:
    """确保 state 里有合同类型；没有则自动分类"""
    if state.get("contract_type"):
        return None
    out = _tool_classify({}, state, box)
    return out.get("error")


def _ensure_clauses(state: dict, box: ToolBox) -> str | None:
    """确保 state 里有条款；没有则自动切分"""
    err = _ensure_text(state, box)
    if err:
        return err
    if state.get("clauses"):
        return None
    out = _tool_split_clauses({}, state, box)
    return out.get("error")


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------
def execute_tool(name: str, args: dict | None, state: dict, box: ToolBox) -> dict:
    """执行一个工具：结果写入 state，返回给模型的精简摘要（异常由调用方主循环兜底转成工具错误）"""
    fn = _TOOL_IMPL.get(name)
    if fn is None:
        return {"error": f"未知工具：{name}"}
    if not isinstance(args, dict):
        args = {}
    return fn(args, state, box)


def tool_names() -> list[str]:
    return [s["function"]["name"] for s in TOOL_SCHEMAS]


def dumps_summary(summary: dict) -> str:
    """工具摘要序列化为 ToolMessage 内容（中文不转义，便于模型阅读与调试）"""
    return json.dumps(summary, ensure_ascii=False)
