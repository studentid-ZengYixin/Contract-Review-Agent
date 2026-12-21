"""intent 节点：合同类型识别"""
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agent.state import ContractState
from app.llm import invoke_with_retry
from app.services.detector import guard
from app.services.rules import normalize_contract_type


class IntentResult(BaseModel):
    contract_type: str = Field(description="合同类型，从枚举中选择：劳动合同、房屋租赁合同、买卖合同、服务合同、保密协议、借款合同、合伙协议、其他")
    confidence: float = Field(description="识别置信度，0-1")


INTENT_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "你是合同类型识别专家。根据合同内容判断其类型，从枚举中选择最匹配的一项：劳动合同、房屋租赁合同、买卖合同、服务合同、保密协议、借款合同、合伙协议、其他。"),
    ("human", "{text}"),
])


def intent_node(state: ContractState, chain) -> dict:
    if state.get("error"):
        return {}
    allow, d = guard("call_llm:intent")
    if not allow:
        return {"error": f"检测器拦截：{d.reason}"}
    # 只取前 3000 字，足够判断类型
    result, err = invoke_with_retry(chain, {"text": state["raw_text"][:3000]})
    if err:
        return {"error": f"合同类型识别失败（{type(err).__name__}）：{err}"}
    # 归一化到标准枚举（去空格/别名映射/未知回退"其他"并告警），避免规则匹配静默失效
    contract_type = normalize_contract_type(result.contract_type)
    return {"contract_type": contract_type, "type_confidence": result.confidence}
