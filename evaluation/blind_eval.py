"""盲标外样本评测：条款级风险定位召回（第二口径）

与 evaluation/eval.py 的区别（A1 可信度短板的解法）：
- 数据：evaluation/blind_data.py 的 10 份新合同，标注用自由文本 risk_note，
  **不引用规则库 risk_type 字段**
- 口径：只看「条款级定位」——模型是否在标注的条款号上输出风险，**不比对风险
  类型字符串**。这测的是"能不能找到真实风险所在的位置"，比规则同源标注的
  "类型字符串匹配"更接近真实发现能力
- 额外发现单独列出供人工核对，不计入召回（避免"多报就高分"）

用法：
    uv run python -m evaluation.blind_eval                     # 跑全量 10 份
    uv run python -m evaluation.blind_eval --save              # 存档结果
    uv run python -m evaluation.blind_eval --engine agent --save   # Agent 引擎（存 _agent 文件，不覆盖 workflow 存档）
    uv run python -m evaluation.blind_eval --cache evaluation/results/blind_predictions.json
        └ 复用预测缓存，零成本复算
"""
import argparse
import json
import os
import tempfile
from pathlib import Path

from evaluation.blind_data import DATA
from evaluation.eval import normalize_clause_no

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def run_predictions(engine: str = "workflow") -> dict:
    from app.services.runner import run_contract

    out = {}
    for item in DATA:
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(item["text"])
        try:
            result = run_contract(path, engine=engine)
        finally:
            os.unlink(path)
        out[item["id"]] = {
            "contract_type": result.get("contract_type", item.get("contract_type", "?")),
            "error": result.get("error", ""),
            "risks": result.get("risks", []),
        }
        print(f"  done {item['id']}  preds={len(out[item['id']]['risks'])}  err={bool(result.get('error'))}")
    return out


def evaluate(preds: dict) -> dict:
    total_gold = 0
    located = 0
    rows = []
    for item in DATA:
        cid = item["id"]
        p = preds.get(cid, {})
        pred_clauses = {normalize_clause_no(r.get("clause_ref")) for r in p.get("risks", [])}
        gold_clauses = []
        for g in item["gold_risks"]:
            g_no = normalize_clause_no(g.get("clause_no"))
            total_gold += 1
            hit = g_no in pred_clauses
            located += 1 if hit else 0
            gold_clauses.append((g_no, g.get("risk_note", ""), hit))

        # 额外发现：预测了但 gold 未标注的条款
        extra = [c for c in pred_clauses if c not in {g[0] for g in gold_clauses}]
        rows.append({
            "id": cid,
            "contract_type": p.get("contract_type", item.get("contract_type", "?")),
            "error": p.get("error", ""),
            "gold_total": len(item["gold_risks"]),
            "located": sum(1 for g in gold_clauses if g[2]),
            "gold_clauses": gold_clauses,
            "extra_clauses": extra,
            "pred_risks": p.get("risks", []),
        })

    recall = located / total_gold if total_gold else 0.0
    return {"located": located, "total_gold": total_gold, "recall": recall, "rows": rows}


def render_report(res: dict) -> str:
    lines = [
        "# 盲标外样本评测报告（条款级风险定位）",
        "",
        "- 样本：10 份新合同（不重复于 30 份评测集），标注为自由文本 risk_note，不引用规则库 risk_type",
        "- 口径：**条款级定位召回**（模型是否在标注条款号上输出风险，不比对类型字符串）",
        f"- 结果：定位命中 {res['located']} / {res['total_gold']}，**条款级召回率 {res['recall']:.1%}**",
        "",
        "> ⚠️ 标注由 AI 依据通用法律常识初标，2026-12-28 由助手逐条复核（AI 复核，非执业律师、未经律师审核），仅作第二口径辅助证据；",
        "> 该指标衡量「能否定位到真实风险所在条款」，与规则同源评测的「类型字符串匹配」口径不同。",
        "> 额外发现逐条核对见 `blind_review_2026-12-28.md`：16 条中 13 条成立（其中 10 条为通用规则「争议管辖」，gold 未覆盖通用规则）。",
        "",
        "## 逐份结果",
        "",
        "| ID | 合同类型 | gold 风险条款 | 定位命中 | 定位召回 | 额外发现条款 |",
        "|---|---|---|---|---|---|",
    ]
    for r in res["rows"]:
        g = r["gold_total"]
        loc = r["located"]
        extra = "、".join(r["extra_clauses"]) or "-"
        err = "（出错）" if r["error"] else ""
        lines.append(f"| {r['id']} | {r['contract_type']}{err} | {g} | {loc} | {loc/g:.0%} | {extra} |")

    lines += ["", "## 漏检明细（gold 有标注但模型未在该条款报出）", ""]
    for r in res["rows"]:
        missed = [f"第{c[0]}条：{c[1]}" for c in r["gold_clauses"] if not c[2]]
        if missed:
            lines.append(f"- **{r['id']}**：{'；'.join(missed)}")
    if not any(c[2] is False for r in res["rows"] for c in r["gold_clauses"]):
        lines.append("- 无")

    lines += ["", "## 额外发现（模型报出但 gold 未标注，需人工核对是否为真实风险）", ""]
    for r in res["rows"]:
        if r["extra_clauses"]:
            for pr in r["pred_risks"]:
                if normalize_clause_no(pr.get("clause_ref")) in r["extra_clauses"]:
                    lines.append(f"- **{r['id']}** 第{normalize_clause_no(pr.get('clause_ref'))}条：{pr.get('risk_type', '')}（{pr.get('level', '')}，conf={pr.get('confidence')}）")
    if not any(r["extra_clauses"] for r in res["rows"]):
        lines.append("- 无")

    lines += ["", "## 结论", "",
              f"1. 条款级定位召回 {res['recall']:.1%}：衡量模型能否锁定合同中真实存在问题的条款位置，",
              "   与规则同源评测（见 README §6）口径不同，二者共同构成「定位能力 + 类型执行能力」的完整证据。",
              "2. 漏检项反映模型对部分自由表述风险的触发不足；额外发现项需人工核对是否为真实风险或误报。",
              "3. 本组样本量小（10 份），结论作趋势参考，不作精确指标承诺。"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default="", help="预测缓存路径（存在则复用，不调 LLM）")
    ap.add_argument("--save", action="store_true", help="存档结果到 results/")
    ap.add_argument("--engine", choices=["workflow", "agent"], default="workflow", help="审查引擎")
    args = ap.parse_args()

    if args.cache and Path(args.cache).exists():
        preds = json.loads(Path(args.cache).read_text(encoding="utf-8"))
        print(f"复用预测缓存：{args.cache}")
    else:
        preds = run_predictions(args.engine)
        if args.cache:
            Path(args.cache).parent.mkdir(parents=True, exist_ok=True)
            Path(args.cache).write_text(json.dumps(preds, ensure_ascii=False, indent=1), encoding="utf-8")

    res = evaluate(preds)
    print(f"引擎={args.engine}  条款级定位召回 = {res['recall']:.1%}（{res['located']}/{res['total_gold']}）")
    report = render_report(res)
    print(report)

    if args.save:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        suffix = "_agent" if args.engine == "agent" else ""
        out = RESULTS_DIR / f"blind_eval{suffix}_2026-12-22.md"
        out.write_text(report, encoding="utf-8")
        cache_out = RESULTS_DIR / f"blind_predictions{suffix}.json"
        cache_out.write_text(json.dumps(preds, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n已存档：{out.name} / {cache_out.name}")


if __name__ == "__main__":
    main()
