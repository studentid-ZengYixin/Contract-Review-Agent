"""LangGraph 状态定义：合同审查全流程的共享状态"""
from typing import Any, List, TypedDict


class ContractState(TypedDict, total=False):
    # 输入
    file_path: str
    # 解析产物
    raw_text: str
    # 类型识别
    contract_type: str
    type_confidence: float
    # 审查计划（plan 节点产出）
    plan: dict
    # 条款切分
    clauses: List[dict]
    # 要素抽取
    terms: dict
    # 风险审查
    risks: List[dict]
    # 报告
    report: str
    # 反思循环控制
    review_attempts: int  # 已发生的重做次数
    needs_rework: bool    # 本轮是否需回灌重做
    rework_reason: str    # 重做原因（供 split/extract 回灌参考）
    # 错误
    error: str
