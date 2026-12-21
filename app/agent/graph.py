"""LangGraph 状态机：parse→intent→plan→split→extract→review→reflect(条件边)→report"""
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
from app.llm import get_llm
from app.services.rules import load_rules


def _route_after_reflect(state: ContractState) -> str:
    """反思条件边：需回灌则重切，否则出报告"""
    return "split" if state.get("needs_rework") else "report"


def build_graph():
    llm = get_llm()
    rules = load_rules()

    intent_chain = INTENT_PROMPT | llm.with_structured_output(IntentResult)
    plan_chain = PLAN_PROMPT | llm.with_structured_output(PlanResult)
    split_chain = SPLIT_PROMPT | llm.with_structured_output(SplitResult)
    extract_chain = EXTRACT_PROMPT | llm.with_structured_output(Terms)
    review_chain = REVIEW_PROMPT | llm.with_structured_output(ReviewResult)

    g = StateGraph(ContractState)
    g.add_node("parse", parse_node)
    g.add_node("intent", partial(intent_node, chain=intent_chain))
    g.add_node("plan", partial(plan_node, chain=plan_chain, rules=rules))
    g.add_node("split", partial(split_node, chain=split_chain))
    g.add_node("extract", partial(extract_node, chain=extract_chain))
    g.add_node("review", partial(review_node, chain=review_chain, rules=rules))
    g.add_node("reflect", reflect_node)
    g.add_node("report", report_node)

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
