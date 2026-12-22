"""错误分析脚本：逐条定位漏检（FN）与误报（FP）并归类汇总

用法：
    uv run python -m evaluation.error_analysis                         # 全量运行（调 LLM）
    uv run python -m evaluation.error_analysis --cache evaluation/results/predictions.json
        └ 若缓存存在则直接读取缓存（零成本复算）；不存在则跑完后写入
    uv run python -m evaluation.error_analysis --markdown evaluation/results/error_analysis.md

归类规则（启发式，人工核对为准）：
- FN（漏检）：
  · 条款未命中：预测里没有任何同条款号的风险点
  · 同条款类型不一致：同条款有预测，但 risk_type 对不上（口径/表述差异）
- FP（误报）：
  · 同条款类型不一致：该条款在 gold 中已标注其他类型风险（多为类型口径差异）
  · gold 未标注：条款号不在 gold 中，或该条款 gold 没有这个风险点（模型多报/标注不全）
"""
import argparse
import json
import os
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from evaluation.dataset import DATASET
from evaluation.eval import match, normalize_clause_no, normalize_type

DEFAULT_CACHE = Path(__file__).resolve().parent / "results" / "predictions.json"


def run_predictions() -> dict:
    from app.agent.graph import build_graph

    graph = build_graph()
    out = {}
    for item in DATASET:
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(item["text"])
        try:
            result = graph.invoke({"file_path": path})
        finally:
            os.unlink(path)
        out[item["id"]] = {
            "contract_type": result.get("contract_type", item.get("contract_type", "?")),
            "error": result.get("error", ""),
            "risks": result.get("risks", []),
        }
        print(f"  done {item['id']}  preds={len(out[item['id']]['risks'])}  err={bool(result.get('error'))}")
    return out


def load_or_run(cache: Path, refresh: bool) -> dict:
    if cache.exists() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8"))
    preds = run_predictions()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(preds, ensure_ascii=False, indent=1), encoding="utf-8")
    return preds


def analyze(preds: dict) -> dict:
    tp = total_gold = total_pred = 0
    fn_rows, fp_rows = [], []
    by_type = defaultdict(lambda: {"gold": 0, "pred": 0, "tp": 0})
    fn_kinds, fp_kinds = Counter(), Counter()
    fn_types, fp_types = Counter(), Counter()
    errors = []

    for item in DATASET:
        cid = item["id"]
        ctype = item.get("contract_type", "?")
        p = preds.get(cid, {})
        if p.get("error"):
            errors.append((cid, p["error"]))
            fn_rows.append((cid, ctype, "-", "整份出错", p["error"]))
            total_gold += len(item["gold_risks"])
            continue
        pred_risks = p.get("risks", [])
        golds = item["gold_risks"]
        matched_gold, matched_pred = set(), set()
        for gi, g in enumerate(golds):
            for pi, pr in enumerate(pred_risks):
                if pi in matched_pred:
                    continue
                if match(pr, g):
                    matched_gold.add(gi)
                    matched_pred.add(pi)
                    break
        tp += len(matched_gold)
        total_gold += len(golds)
        total_pred += len(pred_risks)
        by_type[ctype]["gold"] += len(golds)
        by_type[ctype]["pred"] += len(pred_risks)
        by_type[ctype]["tp"] += len(matched_gold)

        gold_clauses = {normalize_clause_no(g.get("clause_no")) for g in golds}

        for gi, g in enumerate(golds):
            if gi in matched_gold:
                continue
            g_no = normalize_clause_no(g.get("clause_no"))
            same_clause = [r for r in pred_risks if normalize_clause_no(r.get("clause_ref")) == g_no]
            kind = "同条款类型不一致" if same_clause else "条款未命中"
            fn_kinds[kind] += 1
            fn_types[normalize_type(g.get("risk_type"))] += 1
            got = "、".join(normalize_type(r.get("risk_type")) for r in same_clause) or "-"
            fn_rows.append((cid, ctype, f"{g.get('clause_no')} 条 / {g.get('risk_type')}", kind, f"同条款预测: {got}"))

        for pi, r in enumerate(pred_risks):
            if pi in matched_pred:
                continue
            p_no = normalize_clause_no(r.get("clause_ref"))
            if p_no in gold_clauses:
                kind = "同条款类型不一致"
            else:
                kind = "gold 未标注"
            fp_kinds[kind] += 1
            fp_types[normalize_type(r.get("risk_type"))] += 1
            fp_rows.append((cid, ctype, f"{r.get('clause_ref')} / {normalize_type(r.get('risk_type'))}",
                            kind, f"conf={r.get('confidence')} level={r.get('level')}"))

    recall = tp / total_gold if total_gold else 0.0
    precision = tp / total_pred if total_pred else 0.0
    f1 = 2 * recall * precision / (recall + precision) if (recall + precision) else 0.0
    return {
        "tp": tp, "total_gold": total_gold, "total_pred": total_pred,
        "recall": recall, "precision": precision, "f1": f1,
        "fn_rows": fn_rows, "fp_rows": fp_rows,
        "fn_kinds": dict(fn_kinds), "fp_kinds": dict(fp_kinds),
        "fn_types": dict(fn_types), "fp_types": dict(fp_types),
        "by_type": dict(by_type), "errors": errors,
    }


def render_markdown(res: dict) -> str:
    lines = [
        "# 错误分析报告（30 份评测集）",
        "",
        f"- 总 gold：{res['total_gold']}，总预测：{res['total_pred']}，命中：{res['tp']}",
        f"- Recall {res['recall']:.2%} / Precision {res['precision']:.2%} / F1 {res['f1']:.2%}",
        f"- 漏检 FN：{len(res['fn_rows'])} 条；误报 FP：{len(res['fp_rows'])} 条；整份出错：{len(res['errors'])} 份",
        "",
        "## 一、按合同类型",
        "",
        "| 合同类型 | gold | 预测 | 命中 | Recall | Precision |",
        "|---|---|---|---|---|---|",
    ]
    for t, s in res["by_type"].items():
        r = s["tp"] / s["gold"] if s["gold"] else 0
        p = s["tp"] / s["pred"] if s["pred"] else 0
        lines.append(f"| {t} | {s['gold']} | {s['pred']} | {s['tp']} | {r:.1%} | {p:.1%} |")

    lines += ["", "## 二、错误归类统计", ""]
    lines.append("- **漏检（FN）**：" + ("；".join(f"{k} {v} 条" for k, v in res["fn_kinds"].items()) or "无"))
    lines.append("- **误报（FP）**：" + ("；".join(f"{k} {v} 条" for k, v in res["fp_kinds"].items()) or "无"))
    if res["fn_types"]:
        lines.append("- 漏检风险类型分布：" + "、".join(f"{k}×{v}" for k, v in sorted(res["fn_types"].items(), key=lambda x: -x[1])))
    if res["fp_types"]:
        lines.append("- 误报风险类型分布：" + "、".join(f"{k}×{v}" for k, v in sorted(res["fp_types"].items(), key=lambda x: -x[1])))

    lines += ["", "## 三、漏检清单（FN）", "", "| 合同 | 类型 | gold 风险点 | 归类 | 同条款预测 |", "|---|---|---|---|---|"]
    for row in res["fn_rows"]:
        lines.append("| " + " | ".join(str(c).replace("|", "/") for c in row) + " |")

    lines += ["", "## 四、误报清单（FP）", "", "| 合同 | 类型 | 预测风险点 | 归类 | 备注 |", "|---|---|---|---|---|"]
    for row in res["fp_rows"]:
        lines.append("| " + " | ".join(str(c).replace("|", "/") for c in row) + " |")

    n_fn, n_fp = len(res["fn_rows"]), len(res["fp_rows"])
    fn_miss = res["fn_kinds"].get("条款未命中", 0)
    fn_type = res["fn_kinds"].get("同条款类型不一致", 0)
    fp_unlabeled = res["fp_kinds"].get("gold 未标注", 0)
    fp_type = res["fp_kinds"].get("同条款类型不一致", 0)
    top_fp = "、".join(f"{k}×{v}" for k, v in sorted(res["fp_types"].items(), key=lambda x: -x[1])[:4])
    lines += ["", "## 五、结论与改进方向", "",
              f"1. **漏检构成**：条款未命中 {fn_miss} 条 + 同条款类型不一致 {fn_type} 条（共 {n_fn} 条）。"
              + ("条款未命中已清零。" if fn_miss == 0 else
                 "条款未命中多为模型判定「已约定管辖/无风险」未报出，需检查对应规则的 match_hint 表述。")
              + "剩余类型不一致说明同一位置存在多个可套用规则（如“解约条款”vs“模糊表述”），需明确规则优先级。",
              f"2. **误报构成**：gold 未标注 {fp_unlabeled} 条（占 {fp_unlabeled}/{n_fp}），同条款类型不一致 {fp_type} 条。"
              f"误报风险类型 Top：{top_fp or '无'}。前者多为模型额外发现合同缺失条款（如未约定社保/加班工资/租金支付/维修责任），"
              "属真实风险但标注集未收录——建议评测口径将“额外发现”单列人工复核，而不是直接计为误报。",
              "3. **迭代注意**：本报告的第一轮错误分析直接驱动了 R002/R015 match_hint 与 risk_type 枚举约束的修改，"
              "存在对评测集过拟合的风险；指标提升需用盲标外样本复核，面试时应如实说明。"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=str(DEFAULT_CACHE), help="预测缓存路径（存在则复用）")
    ap.add_argument("--refresh", action="store_true", help="忽略缓存重新跑 LLM")
    ap.add_argument("--markdown", default="", help="输出 Markdown 报告路径")
    args = ap.parse_args()

    cache = Path(args.cache)
    preds = load_or_run(cache, args.refresh)
    res = analyze(preds)
    print(f"Recall={res['recall']:.2%}  Precision={res['precision']:.2%}  F1={res['f1']:.2%}")
    print(f"FN={len(res['fn_rows'])}  FP={len(res['fp_rows'])}  errors={len(res['errors'])}")
    print("FN 归类:", res["fn_kinds"])
    print("FP 归类:", res["fp_kinds"])
    if args.markdown:
        out = Path(args.markdown)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_markdown(res), encoding="utf-8")
        print("已写入:", out)


if __name__ == "__main__":
    main()
