"""M4/M2 消融实验：量化 plan 规划与 reflect 反思循环的贡献

跑同一批 30 份评测集、三种配置：
- full       ：plan + reflect（完整版）
- no_plan    ：跳过 LLM plan，直接启用全量适用规则
- no_reflect ：关闭反思循环，审查后直接出报告

对比指标：Recall / Precision / F1、触发重做的合同数、平均耗时
用法：
    uv run python -m evaluation.ablation            # 打印对比
    uv run python -m evaluation.ablation --save     # 结果存档到 evaluation/results/
"""
import argparse
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path

from app.agent.graph import build_graph
from evaluation.dataset import DATASET
from evaluation.eval import match

ROOT = Path(__file__).resolve().parents[1]

CONFIGS = [
    ("full", {"use_plan": True, "use_reflect": True}),
    ("no_plan", {"use_plan": False, "use_reflect": True}),
    ("no_reflect", {"use_plan": True, "use_reflect": False}),
]


def evaluate_config(name: str, graph, items: list[dict]) -> dict:
    tp = total_gold = total_pred = 0
    errors = 0
    reworked = 0
    attempts_total = 0
    t0 = time.perf_counter()

    print(f"\n===== 配置 {name} =====", flush=True)
    for item in items:
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(item["text"])
        try:
            result = graph.invoke({"file_path": path})
        finally:
            os.unlink(path)

        golds = item["gold_risks"]
        if result.get("error"):
            errors += 1
            total_gold += len(golds)
            print(f"  [{name}] {item['id']} ERROR: {str(result['error'])[:100]}", flush=True)
            continue

        preds = result.get("risks", [])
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
        attempts = result.get("review_attempts", 0) or 0
        attempts_total += attempts
        if attempts > 0:
            reworked += 1
        print(f"  [{name}] {item['id']} gold={len(golds)} pred={len(preds)} "
              f"hit={len(matched_gold)} attempts={attempts}", flush=True)

    elapsed = time.perf_counter() - t0
    recall = tp / total_gold if total_gold else 0.0
    precision = tp / total_pred if total_pred else 0.0
    f1 = 2 * recall * precision / (recall + precision) if (recall + precision) else 0.0
    return {
        "name": name, "tp": tp, "gold": total_gold, "pred": total_pred,
        "recall": recall, "precision": precision, "f1": f1,
        "errors": errors, "reworked": reworked, "attempts_total": attempts_total,
        "elapsed": elapsed,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true", help="结果存档到 evaluation/results/")
    args = parser.parse_args()

    results = []
    for name, kwargs in CONFIGS:
        graph = build_graph(**kwargs)
        results.append(evaluate_config(name, graph, DATASET))

    full = results[0]
    lines = []
    lines.append("=" * 78)
    lines.append("消融实验：plan 规划 / reflect 反思循环的贡献（30 份评测集）")
    lines.append("=" * 78)
    lines.append(f"{'配置':<12}{'Recall':<10}{'Precision':<11}{'F1':<10}{'出错':<6}"
                 f"{'触发重做':<9}{'重做总次数':<10}{'耗时(s)'}")
    lines.append("-" * 78)
    for r in results:
        lines.append(f"{r['name']:<12}{r['recall']:<10.2%}{r['precision']:<11.2%}{r['f1']:<10.2%}"
                     f"{r['errors']:<6}{r['reworked']:<9}{r['attempts_total']:<10}{r['elapsed']:.1f}")
    lines.append("-" * 78)
    lines.append("相对 full 的差值（Recall / Precision / F1）：")
    for r in results[1:]:
        lines.append(f"  {r['name']:<12} ΔRecall {r['recall'] - full['recall']:+.2%}  "
                     f"ΔPrecision {r['precision'] - full['precision']:+.2%}  "
                     f"ΔF1 {r['f1'] - full['f1']:+.2%}")
    lines.append("")
    lines.append("说明：no_plan 跳过 LLM 规划、直接使用全部适用规则；no_reflect 关闭质量检查与回灌重做。")
    for line in lines:
        print(line)

    if args.save:
        out_dir = ROOT / "evaluation" / "results"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"ablation_{datetime.now().strftime('%Y-%m-%d')}.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\n结果已存档：{path}")


if __name__ == "__main__":
    main()
