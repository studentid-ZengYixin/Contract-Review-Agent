"""extract 节点：关键要素抽取"""
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agent.state import ContractState


class Terms(BaseModel):
    parties: str = Field(description="合同双方主体，无则填'无'")
    amount: str = Field(description="涉及金额（租金/价款/借款本金等），无则填'无'")
    term: str = Field(description="合同期限，无则填'无'")
    deposit: str = Field(description="押金或定金约定，无则填'无'")
    penalty: str = Field(description="违约金约定，无则填'无'")
    maintenance: str = Field(description="维修/履行责任约定，无则填'无'")
    termination: str = Field(description="提前解约约定，无则填'无'")
    jurisdiction: str = Field(description="争议管辖约定，无则填'无'")
    confidentiality: str = Field(description="保密条款，无则填'无'")
    non_compete: str = Field(description="竞业限制约定，无则填'无'")


EXTRACT_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "你是合同要素抽取专家。从合同条款中抽取关键要素，逐项如实填写，没有的填'无'，不要臆造。{rework_hint}"),
    ("human", "合同类型：{contract_type}\n\n合同条款：\n{clauses}"),
])


def extract_node(state: ContractState, chain) -> dict:
    if state.get("error"):
        return {}
    clauses_text = "\n".join(f"[{c['no']}]{c['title']}\n{c['content']}" for c in state["clauses"])
    rework_reason = state.get("rework_reason")
    hint = f"（上一轮要素抽取质量不足，原因：{rework_reason}，请尽量从条款中找出缺失要素，减少'无'的填写）" if rework_reason else ""
    try:
        result = chain.invoke({
            "contract_type": state.get("contract_type", "其他"),
            "clauses": clauses_text,
            "rework_hint": hint,
        })
    except Exception as e:
        return {"error": f"要素抽取失败（{type(e).__name__}）：{e}"}
    return {"terms": result.model_dump()}
