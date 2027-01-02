"""Agent 轨迹统计（零费用）：读审计库，统计工具序列、步数、降级、错误、费用

用法：
    python -m evaluation.agent_stats
    python -m evaluation.agent_stats --json
    python -m evaluation.agent_stats --db data/audit.db
"""
import argparse
import json
import sqlite3
from collections import Counter

from app.config import settings


def load_traces(db_path: str) -> dict[str, list[dict]]:
    """读审计库，按 trace_id 聚合事件"""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT trace_id, node_name, detail FROM audit_logs ORDER BY id").fetchall()
    finally:
        conn.close()
    traces: dict[str, list[dict]] = {}
    for r in rows:
        traces.setdefault(r["trace_id"], []).append({"node_name": r["node_name"], "detail": r["detail"]})
    return traces


def summarize(traces: dict[str, list[dict]]) -> dict:
    """汇总含 agent_step 事件的轨迹：引擎分布、步数、工具序列、降级/错误、费用"""
    agent = []
    for tid, evs in traces.items():
        steps = [e for e in evs if str(e["node_name"]).startswith("agent_step")]
        if not steps:
            continue
        fin = next((e for e in reversed(evs) if e["node_name"] == "final"), None)
        detail = {}
        if fin and fin.get("detail"):
            try:
                detail = json.loads(fin["detail"])
            except (ValueError, TypeError):
                detail = {}
        seq: list[str] = []
        for s in steps:
            try:
                d = json.loads(s["detail"] or "{}")
            except (ValueError, TypeError):
                continue
            for c in d.get("tool_calls") or []:
                seq.append(str(c.get("name", "")))
        usage = detail.get("usage") or {}
        agent.append({
            "trace_id": tid,
            "engine": detail.get("engine", ""),
            "steps": len(steps),
            "seq": seq,
            "error": detail.get("error", ""),
            "cost": float(usage.get("estimated_cost") or 0.0),
            "elapsed_ms": float(detail.get("elapsed_ms") or 0.0),
        })

    n = len(agent)
    steps_list = [a["steps"] for a in agent]
    costs = [a["cost"] for a in agent]
    seq_counter = Counter(tuple(a["seq"]) for a in agent)
    return {
        "total_traces": len(traces),
        "agent_traces": n,
        "engines": dict(Counter(a["engine"] for a in agent)),
        "steps_dist": {str(k): v for k, v in sorted(Counter(steps_list).items())},
        "avg_steps": round(sum(steps_list) / n, 1) if n else 0,
        "sequences": [
            {"count": c, "length": len(s), "tools": " > ".join(s)} for s, c in seq_counter.most_common()
        ],
        "fallback": sum(1 for a in agent if a["engine"] == "agent_fallback"),
        "errors": sum(1 for a in agent if a["error"]),
        "cost_total": round(sum(costs), 4),
        "cost_avg": round(sum(costs) / n, 4) if n else 0,
        "elapsed_avg_ms": round(sum(a["elapsed_ms"] for a in agent) / n, 1) if n else 0,
    }


def render(s: dict) -> str:
    lines = [
        f"Agent 轨迹统计：agent 轨迹 {s['agent_traces']} / 总 trace {s['total_traces']}",
        f"- 引擎分布：{s['engines']}",
        f"- 步数分布：{s['steps_dist']}（平均 {s['avg_steps']}）",
        f"- 降级 {s['fallback']} 次，错误 {s['errors']} 次",
        f"- 费用合计 ¥{s['cost_total']:.4f}，平均 ¥{s['cost_avg']:.4f}/份；平均耗时 {s['elapsed_avg_ms']:.0f} ms",
        f"- 工具序列（{len(s['sequences'])} 种）：",
    ]
    for item in s["sequences"]:
        lines.append(f"  n={item['count']:>3}  len={item['length']:>2}  {item['tools']}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=settings.audit_db_path, help="审计库路径")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()
    summary = summarize(load_traces(args.db))
    print(json.dumps(summary, ensure_ascii=False, indent=2) if args.json else render(summary))


if __name__ == "__main__":
    main()
