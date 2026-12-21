"""extract 节点：关键要素抽取"""
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agent.state import ContractState
from app.llm import invoke_with_retry
from app.services.detector import guard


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
    ("system", "你是合同要素抽取专家。请从合同条款中抽取以下要素，逐项如实填写，没有的填'无'，不要臆造："
               "parties（合同双方主体）、amount（金额）、term（合同期限）、deposit（押金或定金）、"
               "penalty（违约金）、maintenance（维修或履行责任）、termination（提前解约）、"
               "jurisdiction（争议管辖）、confidentiality（保密）、non_compete（竞业限制）。"
               "请直接输出上述字段的取值。{rework_hint}"),
    ("human", "合同类型：{contract_type}\n\n合同条款：\n{clauses}"),
])


def extract_node(state: ContractState, chain) -> dict:
    if state.get("error"):
        return {}
    allow, d = guard("call_llm:extract")
    if not allow:
        return {"error": f"检测器拦截：{d.reason}"}
    clauses_text = "\n".join(f"[{c['no']}]{c['title']}\n{c['content']}" for c in state["clauses"])
    rework_reason = state.get("rework_reason")
    hint = f"（上一轮要素抽取质量不足，原因：{rework_reason}，请尽量从条款中找出缺失要素，减少'无'的填写）" if rework_reason else ""
    result, err = invoke_with_retry(chain, {
        "contract_type": state.get("contract_type", "其他"),
        "clauses": clauses_text,
        "rework_hint": hint,
    })
    if err:
        return {"error": f"要素抽取失败（{type(err).__name__}）：{err}"}
    return {"terms": result.model_dump()}
