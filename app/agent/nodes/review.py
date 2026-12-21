"""review 节点：风险审查（规则库 + LLM 逐条审查）"""
import json

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agent.state import ContractState


class RiskItem(BaseModel):
    clause_ref: str = Field(description="风险所在条款序号或标题")
    risk_type: str = Field(description="风险类型")
    level: str = Field(description="风险等级：high / medium / low")
    clause_text: str = Field(description="涉及风险的条款原文")
    reason: str = Field(description="风险说明")
    legal_basis: str = Field(description="法律依据")
    suggestion: str = Field(description="修改建议")


class ReviewResult(BaseModel):
    risks: list[RiskItem] = Field(description="审查发现的风险点列表")


REVIEW_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "你是合同审查专家。根据给定的风险规则库，逐条审查合同条款，找出符合规则的风险点。\n\n"
               "风险规则库：\n{rules}\n\n"
               "对每个风险点，必须给出：条款位置、风险类型、风险等级(high/medium/low)、条款原文、风险说明、法律依据、修改建议。"
               "只输出真实存在的风险，不要臆造；条款没有问题的不要输出。"),
    ("human", "合同类型：{contract_type}\n\n合同条款：\n{clauses}"),
])


def review_node(state: ContractState, chain, rules: list) -> dict:
    if state.get("error"):
        return {}
    rules_text = json.dumps(rules, ensure_ascii=False, indent=2)
    clauses_text = "\n".join(f"[{c['no']}]{c['title']}\n{c['content']}" for c in state["clauses"])
    result = chain.invoke({
        "rules": rules_text,
        "contract_type": state.get("contract_type", "其他"),
        "clauses": clauses_text,
    })
    risks = [r.model_dump() for r in result.risks]
    return {"risks": risks}
