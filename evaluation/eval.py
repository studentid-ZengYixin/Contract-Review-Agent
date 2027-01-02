"""量化评测脚本：30 份标注合同跑完整 pipeline，计算 Recall / Precision / F1

用法：
    uv run python -m evaluation.eval                              # workflow 引擎，跑全量 30 份
    uv run python -m evaluation.eval --limit 5                    # 只跑前 5 份（调试）
    uv run python -m evaluation.eval --engine agent               # Agent 引擎（单 Agent + tool-calling 循环）
    uv run python -m evaluation.eval --engine agent --save evaluation/results/agent_v2_agent.json

两种引擎都经 runner.run_contract（同一 trace / 检测器 / 用量口径），
--save 额外落盘逐条指标（步数、工具调用数、LLM 调用次数、费用、耗时、是否降级），
供 evaluation/agent_compare.py 生成对比表。

匹配规则（条款级）：
- clause_ref 与 gold.clause_no 归一化后相等（支持"第四条"与"4"互转）
- risk_type 归一化后相等或互相包含
"""
import argparse
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

from app.agent.graph import build_graph
from app.services.runner import run_contract
from evaluation.dataset import DATASET

_CN = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
       "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def normalize_clause_no(s) -> str:
    """从条款位置中提取规范化序号：'第四条' → '4'，'第 3 条' → '3'"""
    s = str(s or "")
    m = re.search(r"\d+", s)
    if m:
        return m.group(0)
    m = re.search(r"[零一二两三四五六七八九十]+", s)
    if not m:
        return s.strip()
    seg = m.group(0)
    if "十" in seg:
        left, _, right = seg.partition("十")
        tens = _CN.get(left, 1) if left else 1
        ones = _CN.get(right, 0) if right else 0
        return str(tens * 10 + ones)
    return str(_CN.get(seg, seg))


def normalize_type(s) -> str:
    return str(s or "").replace(" ", "").strip()


def match(pred: dict, gold: dict) -> bool:
    """条款号相等 + 风险类型相等或互相包含，视为命中

    缺失型风险（gold["missing"]=True，如"未约定维修责任"）没有对应条款位置，
    只比风险类型，不要求条款号一致。
    """
    pt = normalize_type(pred.get("risk_type"))
    gt = normalize_type(gold.get("risk_type"))
    if not pt or not gt:
        return False
    if not gold.get("missing") and normalize_clause_no(pred.get("clause_ref")) != normalize_clause_no(gold.get("clause_no")):
        return False
    return gt == pt or gt in pt or pt in gt


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _percentile(values: list[float], p: float) -> float:
    """最近秩法分位数（p 取 0~1）"""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * p))))
    return ordered[idx]


def evaluate(limit: int = None, engine: str = "workflow", save: str | None = None) -> dict:
    graph = build_graph()
    items = DATASET if limit is None else DATASET[:limit]

    tp = total_gold = total_pred = 0
    rows = []
    records = []

    for item in items:
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(item["text"])
        try:
            result = run_contract(path, graph=graph, engine=engine)
        finally:
            os.unlink(path)

        usage = result.get("usage") or {}
        meta = {
            "engine": result.get("engine", engine),
            "steps": result.get("steps", 0),
            "tool_calls": result.get("tool_calls", 0),
            "llm_calls": usage.get("calls", 0),
            "cost": usage.get("estimated_cost", 0.0),
            "elapsed_ms": result.get("elapsed_ms", 0.0),
            "fallback_reason": result.get("fallback_reason", ""),
        }

        if result.get("error"):
            total_gold += len(item["gold_risks"])
            rows.append((item["id"], "ERROR", len(item["gold_risks"]), 0, 0, result["error"]))
            records.append({"id": item["id"], "contract_type": "ERROR", "gold": len(item["gold_risks"]),
                            "pred": 0, "hit": 0, "error": result["error"], "risks": [], **meta})
            continue

        preds = result.get("risks", [])
        golds = item["gold_risks"]
        matched_gold, matched_pred = set(), set()
        for gi, g in enumerate(golds):
            for pi, p in enumerate(preds):
                if pi in matched_pred:
                    continue
                if match(p, g):
                    matched_gold.add(gi)
                    matched_pred.add(pi)
                    break

        tp += len(matched_gold)
        total_gold += len(golds)
        total_pred += len(preds)
        rows.append((item["id"], result.get("contract_type", "?"),
                     len(golds), len(preds), len(matched_gold), ""))
        records.append({
            "id": item["id"], "contract_type": result.get("contract_type", "?"),
            "gold": len(golds), "pred": len(preds), "hit": len(matched_gold), "error": "",
            "risks": [{"clause_ref": r.get("clause_ref", ""), "risk_type": r.get("risk_type", ""),
                       "level": r.get("level", "")} for r in preds],
            **meta,
        })

    recall = tp / total_gold if total_gold else 0.0
    precision = tp / total_pred if total_pred else 0.0
    f1 = 2 * recall * precision / (recall + precision) if (recall + precision) else 0.0

    elapsed = [r["elapsed_ms"] for r in records]
    metrics = {
        "recall": recall, "precision": precision, "f1": f1,
        "tp": tp, "total_gold": total_gold, "total_pred": total_pred,
        "avg_steps": round(_mean([r["steps"] for r in records]), 2),
        "avg_tool_calls": round(_mean([r["tool_calls"] for r in records]), 2),
        "avg_llm_calls": round(_mean([r["llm_calls"] for r in records]), 2),
        "avg_cost": round(_mean([r["cost"] for r in records]), 6),
        "avg_elapsed_ms": round(_mean(elapsed), 1),
        "p50_elapsed_ms": round(_percentile(elapsed, 0.5), 1),
        "p95_elapsed_ms": round(_percentile(elapsed, 0.95), 1),
        "fallback_count": sum(1 for r in records if r["engine"] == "agent_fallback"),
        "fallback_rate": round(sum(1 for r in records if r["engine"] == "agent_fallback") / len(records), 4) if records else 0.0,
        "error_count": sum(1 for r in records if r["error"]),
    }

    print(f"{'ID':<6}{'类型':<14}{'gold':<6}{'预测':<6}{'命中':<6}备注")
    for row in rows:
        print(f"{row[0]:<6}{row[1]:<14}{row[2]:<6}{row[3]:<6}{row[4]:<6}{row[5]}")
    print("-" * 56)
    print(f"引擎={engine}  总 gold={total_gold}  总预测={total_pred}  命中={tp}")
    print(f"Recall    = {recall:.2%}")
    print(f"Precision = {precision:.2%}")
    print(f"F1        = {f1:.2%}")
    print(f"平均步数={metrics['avg_steps']}  平均工具调用={metrics['avg_tool_calls']}  "
          f"平均LLM调用={metrics['avg_llm_calls']}  平均费用=¥{metrics['avg_cost']:.4f}  "
          f"平均耗时={metrics['avg_elapsed_ms']}ms（p50={metrics['p50_elapsed_ms']} / p95={metrics['p95_elapsed_ms']}）  "
          f"降级={metrics['fallback_count']}")

    payload = {
        "engine": engine,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "limit": limit,
        "metrics": metrics,
        "items": records,
    }
    if save:
        out = Path(save)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已保存: {out}")
    return payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 份（调试用）")
    parser.add_argument("--engine", choices=["workflow", "agent"], default="workflow", help="审查引擎")
    parser.add_argument("--save", default=None, help="逐条指标落盘路径（JSON），供 agent_compare 生成对比表")
    args = parser.parse_args()
    evaluate(args.limit, engine=args.engine, save=args.save)


if __name__ == "__main__":
    main()
