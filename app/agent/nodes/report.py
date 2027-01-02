"""report 节点：审查报告生成（纯格式化，不依赖 LLM）"""
from app.agent.state import ContractState
from app.services import audit
from app.services.detector import guard
from app.services.guard_text import check_report

LEVEL_LABELS = [("high", "高风险"), ("medium", "中风险"), ("low", "低风险")]


def report_node(state: ContractState) -> dict:
    if state.get("error"):
        return {}
    allow, d = guard("export_report", {"target": "memory"})
    if not allow:
        return {"error": f"检测器拦截：{d.reason}"}
    risks = state.get("risks", [])
    high = [r for r in risks if r.get("level") == "high"]
    medium = [r for r in risks if r.get("level") == "medium"]
    low = [r for r in risks if r.get("level") == "low"]

    plan = state.get("plan") or {}
    dims = plan.get("focus_dimensions") or []
    attempts = state.get("review_attempts", 0)

    lines = [
        "# 合同审查报告",
        "",
        "## 一、合同概况",
        f"- 合同类型：{state.get('contract_type', '未知')}",
        f"- 审查重点：{'、'.join(dims) if dims else '全量规则'}",
        f"- 风险点统计：高风险 {len(high)} 项，中风险 {len(medium)} 项，低风险 {len(low)} 项",
    ]
    if attempts:
        lines.append(f"- 反思重做次数：{attempts}")

    grouped = [("高风险", high), ("中风险", medium), ("低风险", low)]
    for label, items in grouped:
        if not items:
            continue
        lines.append("")
        lines.append(f"## {label}（{len(items)} 项）")
        for i, r in enumerate(items, 1):
            lines.append("")
            lines.append(f"### {label} {i}：{r.get('risk_type', '')}")
            lines.append(f"- 条款位置：{r.get('clause_ref', '')}")
            lines.append(f"- 条款原文：{r.get('clause_text', '')}")
            lines.append(f"- 风险说明：{r.get('reason', '')}")
            lines.append(f"- 法律依据：{r.get('legal_basis', '')}")
            lines.append(f"- 修改建议：{r.get('suggestion', '')}")
            conf = r.get('confidence')
            if conf is not None:
                lines.append(f"- 置信度：{conf}")

    if not risks:
        lines += ["", "## 二、审查结果", "未发现明显风险点。"]

    lines += [
        "",
        "---",
        "> 免责声明：本报告由 AI 辅助生成，仅供合同初审参考，不构成法律意见；正式签署前请咨询执业律师。",
    ]

    report = "\n".join(lines)
    warnings = check_report(report)
    if warnings:
        audit.log_security_event("output_guard", {"action": "warn", "warnings": warnings})
    return {"report": report}
