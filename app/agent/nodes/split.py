"""split 节点：条款切分"""
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agent.state import ContractState


class Clause(BaseModel):
    no: str = Field(description="条款序号，如'第一条'")
    title: str = Field(description="条款标题，如'违约责任'")
    content: str = Field(description="该条款的完整内容")


class SplitResult(BaseModel):
    clauses: list[Clause] = Field(description="切分后的条款列表")


SPLIT_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "你是合同条款切分专家。将合同全文切分为独立条款，保留每条的顺序号、标题和完整内容。不要遗漏任何条款，也不要合并不同条款。{rework_hint}"),
    ("human", "{text}"),
])


def split_node(state: ContractState, chain) -> dict:
    if state.get("error"):
        return {}
    rework_reason = state.get("rework_reason")
    hint = f"（上一轮切分质量不足，原因：{rework_reason}，请重新切分并改进切分质量）" if rework_reason else ""
    try:
        result = chain.invoke({"text": state["raw_text"], "rework_hint": hint})
    except Exception as e:
        return {"error": f"条款切分失败（{type(e).__name__}）：{e}"}
    clauses = [c.model_dump() for c in result.clauses]
    return {"clauses": clauses}
