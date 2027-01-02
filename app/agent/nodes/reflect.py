"""reflect 节点：反思循环（无 LLM，规则判断）

审查后检查切分/抽取/审查质量，不足则回灌 split/extract 重做；最多重做 MAX_RETRY 次，
超限强制走 report（降级不卡死）。
"""
from app.agent.state import ContractState

MAX_RETRY = 2            # 最多重做次数
MIN_CLAUSES = 3          # 条款数下限
MAX_CLAUSES = 50         # 条款数上限
TERMS_EMPTY_RATIO = 0.6  # 要素"无"占比阈值
MIN_AVG_CONFIDENCE = 0.5  # 风险平均置信度下限


def quality_check(clauses: list, terms: dict, risks: list) -> tuple[bool, list[str], dict]:
    """三条硬标准质量自检（纯函数，无 LLM）：reflect 节点与 Agent 的 check_quality 工具共用。

    返回 (是否通过, 不通过原因列表, 指标)。阈值与 v1 reflect 完全一致，不改口径。
    """
    clauses = clauses or []
    terms = terms or {}
    risks = risks or []

    reasons = []

    # 1. 条款数异常
    if len(clauses) < MIN_CLAUSES:
        reasons.append(f"切分条款过少（{len(clauses)} 条 < {MIN_CLAUSES}）")
    elif len(clauses) > MAX_CLAUSES:
        reasons.append(f"切分条款过多（{len(clauses)} 条 > {MAX_CLAUSES}）")

    # 2. 要素"无"占比过高
    empty = 0
    if terms:
        total = len(terms)
        empty = sum(1 for v in terms.values() if not v or v == "无")
        if total and empty / total > TERMS_EMPTY_RATIO:
            reasons.append(f"要素缺失过多（{empty}/{total} 项为'无'）")

    # 3. 审查平均置信度过低（仅在有风险点时评估）
    avg = None
    if risks:
        confs = [float(r.get("confidence", 0.0)) for r in risks]
        avg = sum(confs) / len(confs)
        if avg < MIN_AVG_CONFIDENCE:
            reasons.append(f"审查平均置信度过低（{avg:.2f} < {MIN_AVG_CONFIDENCE}）")

    metrics = {
        "clauses": len(clauses),
        "risks": len(risks),
        "terms_total": len(terms),
        "terms_missing": empty,
        "avg_confidence": round(avg, 3) if avg is not None else None,
    }
    return (not reasons), reasons, metrics


def reflect_node(state: ContractState) -> dict:
    if state.get("error"):
        # 出错时显式清除 needs_rework，避免条件边继续回灌 split 形成死循环
        return {"needs_rework": False}
    ok, reasons, _ = quality_check(state.get("clauses", []), state.get("terms") or {}, state.get("risks", []))

    # 质量不足且未超重做上限 → 本轮回灌重做
    completed = state.get("review_attempts", 0)
    needs_rework = bool(reasons) and completed < MAX_RETRY
    if needs_rework:
        completed += 1

    return {
        "needs_rework": needs_rework,
        "review_attempts": completed,
        "rework_reason": "；".join(reasons),
    }
