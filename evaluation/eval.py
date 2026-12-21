"""量化评测脚本：30 份标注合同跑完整 pipeline，计算 Recall / Precision / F1

用法：
    uv run python -m evaluation.eval              # 跑全量 30 份
    uv run python -m evaluation.eval --limit 5    # 只跑前 5 份（调试）

匹配规则（条款级）：
- clause_ref 与 gold.clause_no 归一化后相等（支持"第四条"与"4"互转）
- risk_type 归一化后相等或互相包含
"""
import argparse
import os
import re
import tempfile

from app.agent.graph import build_graph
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
    """条款号相等 + 风险类型相等或互相包含，视为命中"""
    if normalize_clause_no(pred.get("clause_ref")) != normalize_clause_no(gold.get("clause_no")):
        return False
    pt = normalize_type(pred.get("risk_type"))
    gt = normalize_type(gold.get("risk_type"))
    if not pt or not gt:
        return False
    return gt == pt or gt in pt or pt in gt


def evaluate(limit: int = None) -> dict:
    graph = build_graph()
    items = DATASET if limit is None else DATASET[:limit]

    tp = total_gold = total_pred = 0
    rows = []

    for item in items:
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(item["text"])
        try:
            result = graph.invoke({"file_path": path})
        finally:
            os.unlink(path)

        if result.get("error"):
            total_gold += len(item["gold_risks"])
            rows.append((item["id"], "ERROR", len(item["gold_risks"]), 0, 0, result["error"]))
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

    recall = tp / total_gold if total_gold else 0.0
    precision = tp / total_pred if total_pred else 0.0
    f1 = 2 * recall * precision / (recall + precision) if (recall + precision) else 0.0

    print(f"{'ID':<6}{'类型':<14}{'gold':<6}{'预测':<6}{'命中':<6}备注")
    for row in rows:
        print(f"{row[0]:<6}{row[1]:<14}{row[2]:<6}{row[3]:<6}{row[4]:<6}{row[5]}")
    print("-" * 56)
    print(f"总 gold={total_gold}  总预测={total_pred}  命中={tp}")
    print(f"Recall    = {recall:.2%}")
    print(f"Precision = {precision:.2%}")
    print(f"F1        = {f1:.2%}")
    return {"recall": recall, "precision": precision, "f1": f1, "tp": tp,
            "total_gold": total_gold, "total_pred": total_pred}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 份（调试用）")
    args = parser.parse_args()
    evaluate(args.limit)


if __name__ == "__main__":
    main()
