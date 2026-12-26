"""plan 节点：自主规划审查维度与启用规则子集（Agent 感核心之一）"""
import json

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agent.state import ContractState
from app.services.detector import guard
from app.services.rules import filter_applicable_rules, rule_digest


class PlanResult(BaseModel):
    focus_dimensions: list[str] = Field(description="重点审查维度，如 ['违约金', '竞业限制', '保密条款']")
    selected_rule_ids: list[str] = Field(description="启用的规则 id 列表，从给定候选规则库中选择")
    reason: str = Field(description="规划理由，说明为何聚焦这些维度与规则")


PLAN_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "你是合同审查规划专家。根据合同类型与合同内容（前段），自主决定本轮审查重点："
     "从给定的候选规则库中选择要启用的规则（用 rule_id 表示），并说明理由。"
     "候选规则均已适配当前合同类型，应尽量全部启用，宁全毋漏；"
     "仅当某规则与合同内容明显无关时才排除。"),
    ("human",
     "合同类型：{contract_type}\n\n合同文本（前段）：\n{text}\n\n候选规则库：\n{rules}"),
])


def plan_node(state: ContractState, chain, rules: list) -> dict:
    if state.get("error"):
        return {}
    allow, d = guard("call_llm:plan")
    if not allow:
        return {"error": f"检测器拦截：{d.reason}"}

    contract_type = state.get("contract_type", "其他")
    # 只把适用于当前类型的规则作为候选，避免 LLM 选中不适用的规则
    candidates = filter_applicable_rules(rules, contract_type)

    def _fallback() -> dict:
        return {
            "focus_dimensions": [],
            "selected_rule_ids": [r["rule_id"] for r in candidates],
            "reason": "规划失败或未选出规则，降级为全量适用规则",
        }

    try:
        result = chain.invoke({
            "contract_type": contract_type,
            "text": state["raw_text"][:3000],
            "rules": json.dumps(rule_digest(candidates), ensure_ascii=False),
        })
    except Exception:
        return {"plan": _fallback()}

    # 校验：selected_rule_ids 必须是候选规则的子集
    valid_ids = {r["rule_id"] for r in candidates}
    selected = [rid for rid in result.selected_rule_ids if rid in valid_ids]
    # 选中过少可能过度聚焦导致漏检，回退全量候选（保障 Recall）
    if len(selected) < max(1, int(len(candidates) * 0.6)):
        return {
            "plan": {
                "focus_dimensions": result.focus_dimensions,
                "selected_rule_ids": [r["rule_id"] for r in candidates],
                "reason": result.reason + "（选中规则过少，已兜底启用全量适用规则）",
            }
        }

    return {
        "plan": {
            "focus_dimensions": result.focus_dimensions,
            "selected_rule_ids": selected,
            "reason": result.reason,
        }
    }
