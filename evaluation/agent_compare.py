"""Agent vs Workflow 对比表：读两份评测 JSON（evaluation.eval --save 的产物），输出 Markdown

用法：
    uv run python -m evaluation.agent_compare \
        --workflow evaluation/results/agent_v2_workflow.json \
        --agent evaluation/results/agent_v2_agent.json \
        --out evaluation/results/agent_v2_compare.md

判定线（方案 §8，提前写死，避免事后找理由）：
- agent F1 ≥ workflow F1 − 2pp，且平均步数 ≤ 12、单份费用 ≤ ¥0.06 → 默认切 agent
- agent F1 低 2–5pp → workflow 保持默认，agent 作为可选引擎，如实披露
- agent F1 低 > 5pp → 回滚：agent 不对外，写复盘
"""
import argparse
import json
from pathlib import Path

# 判定线常量（改这里等于改判定标准，需同步文档）
F1_TOLERANCE_SWITCH = 0.02   # 允许下降 2 个百分点
F1_TOLERANCE_KEEP = 0.05     # 下降 2~5pp 保留为可选；超过 5pp 回滚
MAX_AVG_STEPS = 12
MAX_AVG_COST = 0.06          # 元 / 份


def _pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def _delta(agent_val: float, workflow_val: float, fmt=_pct) -> str:
    d = agent_val - workflow_val
    sign = "+" if d >= 0 else ""
    return f"{sign}{d * 100:.2f}pp" if fmt is _pct else f"{sign}{d:.4f}"


def verdict(workflow: dict, agent: dict) -> str:
    """按方案 §8 的判定线给出结论"""
    wf_f1 = workflow["metrics"]["f1"]
    ag_f1 = agent["metrics"]["f1"]
    ag = agent["metrics"]
    if ag_f1 >= wf_f1 - F1_TOLERANCE_SWITCH and ag["avg_steps"] <= MAX_AVG_STEPS and ag["avg_cost"] <= MAX_AVG_COST:
        return "默认切 agent（F1 不降超过 2pp、平均步数 ≤ 12、单份 ≤ ¥0.06）"
    if ag_f1 >= wf_f1 - F1_TOLERANCE_KEEP:
        return "workflow 保持默认，agent 作为可选引擎，如实披露"
    return "回滚：agent 不对外，写复盘（重点查工具粒度 / 提示词问题）"


def render(workflow: dict, agent: dict) -> str:
    w = workflow["metrics"]
    a = agent["metrics"]
    rows = [
        ("F1", _pct(w["f1"]), _pct(a["f1"]), _delta(a["f1"], w["f1"])),
        ("Recall", _pct(w["recall"]), _pct(a["recall"]), _delta(a["recall"], w["recall"])),
        ("Precision", _pct(w["precision"]), _pct(a["precision"]), _delta(a["precision"], w["precision"])),
        ("命中 / gold / 预测", f"{w['tp']} / {w['total_gold']} / {w['total_pred']}",
         f"{a['tp']} / {a['total_gold']} / {a['total_pred']}", "—"),
        ("平均步数", f"{w['avg_steps']}", f"{a['avg_steps']}", f"{a['avg_steps'] - w['avg_steps']:+.2f}"),
        ("平均工具调用数", f"{w['avg_tool_calls']}", f"{a['avg_tool_calls']}", f"{a['avg_tool_calls'] - w['avg_tool_calls']:+.2f}"),
        ("平均 LLM 调用次数", f"{w['avg_llm_calls']}", f"{a['avg_llm_calls']}", f"{a['avg_llm_calls'] - w['avg_llm_calls']:+.2f}"),
        ("平均费用（¥/份）", f"{w['avg_cost']:.4f}", f"{a['avg_cost']:.4f}", f"{a['avg_cost'] - w['avg_cost']:+.4f}"),
        ("平均耗时（ms）", f"{w['avg_elapsed_ms']}", f"{a['avg_elapsed_ms']}", f"{a['avg_elapsed_ms'] - w['avg_elapsed_ms']:+.1f}"),
        ("p50 / p95 耗时（ms）", f"{w['p50_elapsed_ms']} / {w['p95_elapsed_ms']}", f"{a['p50_elapsed_ms']} / {a['p95_elapsed_ms']}", "—"),
        ("降级率", "—", f"{a['fallback_count']} 份（{a['fallback_rate'] * 100:.1f}%）", "—"),
        ("错误数", f"{w['error_count']}", f"{a['error_count']}", "—"),
    ]

    lines = [
        "# Agent vs Workflow 对比（同一评测集）",
        "",
        f"- 生成时间：{agent.get('created_at', '')}",
        f"- 数据来源：workflow = `{workflow.get('engine', 'workflow')}`（{workflow.get('created_at', '')}），"
        f"agent = `{agent.get('engine', 'agent')}`（{agent.get('created_at', '')}）",
        "- 口径：两引擎都经 `runner.run_contract`（同一 trace / 检测器 / 用量统计）；"
        "workflow 的「步数」为固定 8 个节点、「工具调用数」为 0（无模型自选工具）。",
        "",
        "| 指标 | workflow | agent | 差值（agent − workflow） |",
        "|---|---|---|---|",
    ]
    lines += [f"| {name} | {wv} | {av} | {dv} |" for name, wv, av, dv in rows]
    lines += [
        "",
        "## 判定（按方案 §8 提前写死的判定线）",
        "",
        f"**{verdict(workflow, agent)}**",
        "",
        "> 纪律：首次跑出的结果不许改；若降级/失败，如实写入本表并在 README 披露。",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workflow", required=True, help="workflow 引擎评测 JSON")
    parser.add_argument("--agent", required=True, help="agent 引擎评测 JSON")
    parser.add_argument("--out", default="evaluation/results/agent_v2_compare.md", help="输出 Markdown 路径")
    args = parser.parse_args()

    workflow = json.loads(Path(args.workflow).read_text(encoding="utf-8"))
    agent = json.loads(Path(args.agent).read_text(encoding="utf-8"))
    md = render(workflow, agent)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    print(f"\n已写入: {out}")


if __name__ == "__main__":
    main()
