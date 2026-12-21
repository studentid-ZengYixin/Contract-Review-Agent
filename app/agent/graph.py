"""LangGraph 状态机：parse→intent→plan→split→extract→review→reflect(条件边)→report"""
import time
from functools import partial

from langgraph.graph import END, StateGraph

from app.agent.nodes.extract import EXTRACT_PROMPT, Terms, extract_node
from app.agent.nodes.intent import INTENT_PROMPT, IntentResult, intent_node
from app.agent.nodes.parse import parse_node
from app.agent.nodes.plan import PLAN_PROMPT, PlanResult, plan_node
from app.agent.nodes.reflect import reflect_node
from app.agent.nodes.report import report_node
from app.agent.nodes.review import REVIEW_PROMPT, ReviewResult, review_node
from app.agent.nodes.split import SPLIT_PROMPT, SplitResult, split_node
from app.agent.state import ContractState
from app.llm import get_llm, structured_chain
from app.services import audit
from app.services.rules import filter_applicable_rules, load_rules


def _plan_all_rules_node(state: ContractState, rules: list) -> dict:
    """消融用：跳过 LLM plan，直接启用全部适用规则"""
    if state.get("error"):
        return {}
    candidates = filter_applicable_rules(rules, state.get("contract_type", "其他"))
    return {
        "plan": {
            "focus_dimensions": [],
            "selected_rule_ids": [r["rule_id"] for r in candidates],
            "reason": "消融实验：无 plan，全量适用规则",
        }
    }


def _no_reflect_node(state: ContractState) -> dict:
    """消融用：关闭反思循环，审查完直接出报告"""
    return {"needs_rework": False}


def _route_after_reflect(state: ContractState) -> str:
    """反思条件边：需回灌则重切，否则出报告。

    注意：error 是短路信号（各节点遇到 error 直接返回 {}），必须优先走 report 结束，
    否则上一轮遗留的 needs_rework=True 会让条件边在出错后无限回到 split（死循环）。
    """
    if state.get("error"):
        return "report"
    return "split" if state.get("needs_rework") else "report"


def _instrument(name: str, fn):
    """节点包装：记录节点耗时到审计日志（PRD 4.9），并标记当前节点名"""
    def wrapped(state: ContractState):
        with audit.node_scope(name):
            t0 = time.perf_counter()
            try:
                return fn(state)
            finally:
                audit.log_node(name, (time.perf_counter() - t0) * 1000)
    return wrapped


def build_graph(use_plan: bool = True, use_reflect: bool = True):
    """构建审查图。

    use_plan / use_reflect 仅用于消融实验（evaluation/ablation.py）：
    - use_plan=False：跳过 LLM plan，直接启用全量适用规则
    - use_reflect=False：关闭反思循环，审查后直接出报告
    """
    llm = get_llm()
    rules = load_rules()

    intent_chain = structured_chain(INTENT_PROMPT, IntentResult, llm)
    plan_chain = structured_chain(PLAN_PROMPT, PlanResult, llm)
    split_chain = structured_chain(SPLIT_PROMPT, SplitResult, llm)
    extract_chain = structured_chain(EXTRACT_PROMPT, Terms, llm)
    review_chain = structured_chain(REVIEW_PROMPT, ReviewResult, llm)

    g = StateGraph(ContractState)
    g.add_node("parse", _instrument("parse", parse_node))
    g.add_node("intent", _instrument("intent", partial(intent_node, chain=intent_chain)))
    if use_plan:
        g.add_node("plan", _instrument("plan", partial(plan_node, chain=plan_chain, rules=rules)))
    else:
        g.add_node("plan", _instrument("plan", partial(_plan_all_rules_node, rules=rules)))
    g.add_node("split", _instrument("split", partial(split_node, chain=split_chain)))
    g.add_node("extract", _instrument("extract", partial(extract_node, chain=extract_chain)))
    g.add_node("review", _instrument("review", partial(review_node, chain=review_chain, rules=rules)))
    if use_reflect:
        g.add_node("reflect", _instrument("reflect", reflect_node))
    else:
        g.add_node("reflect", _instrument("reflect", _no_reflect_node))
    g.add_node("report", _instrument("report", report_node))

    g.set_entry_point("parse")
    g.add_edge("parse", "intent")
    g.add_edge("intent", "plan")
    g.add_edge("plan", "split")
    g.add_edge("split", "extract")
    g.add_edge("extract", "review")
    g.add_edge("review", "reflect")
    g.add_conditional_edges(
        "reflect",
        _route_after_reflect,
        {"split": "split", "report": "report"},
    )
    g.add_edge("report", END)

    return g.compile()
