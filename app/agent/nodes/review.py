"""review 节点：风险审查（计划内规则 + LLM 逐条审查）"""
import json

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agent.state import ContractState
from app.llm import invoke_with_retry
from app.services.detector import guard
from app.services.rules import filter_applicable_rules


class RiskItem(BaseModel):
    clause_ref: str = Field(description="风险所在条款序号或标题")
    risk_type: str = Field(description="风险类型")
    level: str = Field(description="风险等级：high / medium / low")
    clause_text: str = Field(description="涉及风险的条款原文")
    reason: str = Field(description="风险说明")
    legal_basis: str = Field(description="法律依据")
    suggestion: str = Field(description="修改建议")
    confidence: float = Field(description="该风险点判定置信度，0-1")


class ReviewResult(BaseModel):
    risks: list[RiskItem] = Field(description="审查发现的风险点列表")


REVIEW_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "你是合同审查专家。根据给定的风险规则库，逐条审查合同条款，找出符合规则的风险点。\n\n"
               "风险规则库：\n{rules}\n\n"
               "对每个风险点，必须给出：条款位置、风险类型、风险等级(high/medium/low)、条款原文、风险说明、法律依据、修改建议、置信度(0-1)。"
               "其中'风险类型'必须直接引用命中规则的 risk_type 字段值，不要自创表述。"
               "只输出真实存在的风险，不要臆造；条款没有问题的不要输出。"),
    ("human", "合同类型：{contract_type}\n\n合同条款：\n{clauses}"),
])


def review_node(state: ContractState, chain, rules: list) -> dict:
    if state.get("error"):
        return {}
    allow, d = guard("call_llm:review")
    if not allow:
        return {"error": f"检测器拦截：{d.reason}"}
    # 只针对计划内规则审查（PRD 4.5）；计划缺失时降级为全量适用规则
    selected_ids = set((state.get("plan") or {}).get("selected_rule_ids") or [])
    if selected_ids:
        active_rules = [r for r in rules if r["rule_id"] in selected_ids]
    else:
        active_rules = filter_applicable_rules(rules, state.get("contract_type", "其他"))

    rules_text = json.dumps(active_rules, ensure_ascii=False, indent=2)
    clauses_text = "\n".join(f"[{c['no']}]{c['title']}\n{c['content']}" for c in state["clauses"])
    result, err = invoke_with_retry(chain, {
        "rules": rules_text,
        "contract_type": state.get("contract_type", "其他"),
        "clauses": clauses_text,
    })
    if err:
        return {"error": f"风险审查失败（{type(err).__name__}）：{err}"}
    risks = [r.model_dump() for r in result.risks]
    return {"risks": risks}
