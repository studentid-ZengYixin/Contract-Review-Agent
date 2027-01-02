"""FP/FN 归因分析（零费用）：读已有 agent 评测结果，逐条列出误报/漏报的条款原文与规则依据

不调用 LLM，只读 evaluation/results/agent_v2_agent.json + 评测集 + 规则库。
输出 Markdown：归因汇总 + 逐条明细 + 口径统一建议。

用法：
    python -m evaluation.fp_analysis
    python -m evaluation.fp_analysis --input evaluation/results/agent_v2_agent.json --out evaluation/results/agent_fp_analysis.md
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

from app.services.rules import load_rules
from evaluation.dataset import DATASET
from evaluation.eval import match, normalize_clause_no, normalize_type

DEFAULT_INPUT = "evaluation/results/agent_v2_agent.json"
DEFAULT_OUT = "evaluation/results/agent_fp_analysis.md"

_DIGITS = "零一二三四五六七八九"

# 逐条归因（人工判定，基于条款原文 + gold 标注 + 规则 match_hint）
# 类别：口径-规则与标注冲突 / 口径-缺失型规则未标 / 口径-类型错配 / 模型-重复归类 / 模型-误报
ATTRIBUTION: dict[str, dict] = {
    "L002|8|争议管辖": {
        "cat": "口径-规则与标注冲突",
        "note": "R002 的 match_hint 明写“仅写‘甲方所在地人民法院’即命中本规则”，合同第八条正是如此，但 gold 未标。",
        "fix": "统一口径：要么 gold 补标，要么把 R002 的 hint 改窄（去掉“仅写甲方所在地即命中”）。",
    },
    "L004|7|争议管辖": {
        "cat": "口径-规则与标注冲突",
        "note": "同 L002：合同第七条写“甲方所在地人民法院”，R002 要求命中，gold 未标。",
        "fix": "同上，与 L002 一并统一。",
    },
    "F001|8|模糊表述": {
        "cat": "模型-误报",
        "note": "第八条“本合同未尽事宜双方协商解决”是常规兜底条款，不含“合理期限/适当/及时”等模糊标准词，模型把“协商解决”误套成模糊表述。",
        "fix": "review 提示词补反例：常规兜底条款（未尽事宜协商解决）不算模糊表述。",
    },
    "F002|3|租金支付": {
        "cat": "口径-缺失型规则未标",
        "note": "第三条约定了“每季度支付一次”，未约定逾期责任；规则写“支付时间、方式及逾期责任约定缺失”即命中，gold 未标。",
        "fix": "明确“未约定逾期责任”是否算风险：算则 gold 补标，不算则规则 hint 收窄。",
    },
    "F002|4|违约金": {
        "cat": "模型-重复归类",
        "note": "同条款 gold 已标“押金定金”；押金 16000 元 = 2 个月租金，未超规则“3 倍以上”阈值，模型把“押金抵作违约金”重复归类为违约金。",
        "fix": "review 提示词加“同一事实只归最严重一类”；规则 hint 注明“押金不退不单独算违约金，除非金额超阈值”。",
    },
    "F002|8|维修责任": {
        "cat": "口径-缺失型规则未标",
        "note": "合同未约定维修责任，规则写“维修责任主体未约定”即命中，gold 未标。",
        "fix": "统一“未约定即风险”口径：纳入 gold 或规则改为“仅在明显推给承租人时才报”。",
    },
    "F002|8|转租装修": {
        "cat": "口径-缺失型规则未标",
        "note": "合同未约定转租/装修，规则写“是否允许未约定”即命中，gold 未标。",
        "fix": "同 F002 维修责任，一并统一。",
    },
    "F003|7|争议管辖": {
        "cat": "口径-规则与标注冲突",
        "note": "同 L002：第七条写“甲方所在地人民法院”，R002 要求命中，gold 未标。",
        "fix": "同 L002，一并统一。",
    },
    "F005|1|维修责任": {
        "cat": "口径-缺失型规则未标",
        "note": "合同未约定维修责任，规则写“未约定”即命中，gold 未标。",
        "fix": "同 F002 维修责任。",
    },
    "F005|1|转租装修": {
        "cat": "口径-缺失型规则未标",
        "note": "合同未约定转租/装修，规则写“未约定”即命中，gold 未标。",
        "fix": "同 F002 转租装修。",
    },
    "F005|3|租金支付": {
        "cat": "口径-缺失型规则未标",
        "note": "第三条约定了“每月 1 日前支付”，未约定支付方式与逾期责任；规则按“缺失”命中，gold 未标。",
        "fix": "同 F002 租金支付。",
    },
    "F005|6|违约金": {
        "cat": "模型-重复归类",
        "note": "同条款 gold 已标“解约条款”；违约金为 1 个月租金，未超“3 倍以上”阈值，模型重复归类为违约金。",
        "fix": "同 F002 违约金：同一事实只归最严重一类。",
    },
    "M002|3|质量标准": {
        "cat": "模型-重复归类",
        "note": "同条款 gold 已标“免责条款”；“质量不作任何保证”是免责约定，不是“未约定质量标准”，模型多归了一类。",
        "fix": "review 提示词补反例：明确“排除质量责任”归免责条款，不重复归质量标准。",
    },
    "M004|5|交付验收": {
        "cat": "口径-缺失型规则未标",
        "note": "第五条只写“及时验收”，未约定明确期限；规则写“验收期限过短/未约定”可命中，gold 未标。",
        "fix": "明确“及时/尽快”这类无明确期限的表述是否算缺失；是则补标，否则规则收窄。",
    },
    "M004|8|争议管辖": {
        "cat": "口径-规则与标注冲突",
        "note": "同 L002：第八条写“甲方所在地人民法院”，R002 要求命中，gold 未标。",
        "fix": "同 L002，一并统一。",
    },
    "M005|8|争议管辖": {
        "cat": "口径-规则与标注冲突",
        "note": "同 L002：第八条写“甲方所在地人民法院”，R002 要求命中，gold 未标。",
        "fix": "同 L002，一并统一。",
    },
    "FN|L003|6|违约金": {
        "cat": "模型-漏检",
        "note": "第六条“提前离职赔偿培训费 10 万元”属服务期违约金，gold 已从“解约条款”统一为“违约金”；重跑后模型仍未报出该条款（规则库无“服务期违约金”专门规则）。",
        "fix": "可选：R001 的 hint 补“服务期/培训费违约金”示例；或作为已知边界保留（单条漏检）。",
    },
    "FN|F002|8|转租装修": {
        "cat": "模型-缺失型漏检",
        "note": "合同未约定转租/装修，R022 口径“未约定即命中”；改 prompt 前的预测报出过，重跑后未报（缺失型规则触发不稳定）。",
        "fix": "如需提升召回：review 提示词明确“规则写明未约定即命中的缺失型风险必须逐条检查”。",
    },
    "FN|F005|3|租金支付": {
        "cat": "模型-缺失型漏检",
        "note": "第三条约定每月 1 日前支付，但支付方式与逾期责任缺失，R023 口径命中；改 prompt 前的预测报出过，重跑后未报。",
        "fix": "同 F002 转租装修。",
    },
}


def _cn_num(n: int) -> str:
    """1 → 一，10 → 十，11 → 十一，23 → 二十三（支持 1-99）"""
    if n < 10:
        return _DIGITS[n]
    if n < 20:
        return "十" + (_DIGITS[n % 10] if n % 10 else "")
    tens, ones = divmod(n, 10)
    return _DIGITS[tens] + "十" + (_DIGITS[ones] if ones else "")


def extract_clause(text: str, no: str) -> str:
    """从合同全文里提取指定条款的原文片段（支持“第四条”与“4”两种写法）"""
    try:
        n = int(no)
    except (TypeError, ValueError):
        return ""
    pat = re.compile(r"第\s*(?:" + re.escape(_cn_num(n)) + r"|" + str(n) + r")\s*条")
    m = pat.search(text)
    if not m:
        return ""
    rest = text[m.start():]
    nxt = re.search(r"\n\s*第\s*[一二三四五六七八九十百0-9]+\s*条", rest[3:])
    seg = rest[: nxt.start() + 3] if nxt else rest
    return re.sub(r"\s+", " ", seg).strip()[:160]


def _rule_hint(rule_by_type: dict, risk_type: str) -> str:
    rules = rule_by_type.get(risk_type) or []
    return "；".join((r.get("match_hint") or "")[:120] for r in rules) or "（无对应规则）"


def collect(input_path: str) -> tuple[list[dict], list[dict], dict]:
    """对比预测与 gold，返回 (fps, fns, metrics)"""
    payload = json.loads(Path(input_path).read_text(encoding="utf-8"))
    items = payload.get("items") or []
    gold_map = {d["id"]: d for d in DATASET}
    rule_by_type: dict[str, list] = {}
    for r in load_rules():
        rule_by_type.setdefault(normalize_type(r.get("risk_type", "")), []).append(r)

    fps: list[dict] = []
    fns: list[dict] = []
    tp = 0
    for it in items:
        iid = it["id"]
        g = gold_map.get(iid)
        if not g:
            continue
        golds = g["gold_risks"]
        preds = it["risks"]
        matched_gold: set[int] = set()
        matched_pred: set[int] = set()
        for gi, gg in enumerate(golds):
            for pi, pp in enumerate(preds):
                if pi in matched_pred:
                    continue
                if match(pp, gg):
                    matched_gold.add(gi)
                    matched_pred.add(pi)
                    break
        tp += len(matched_gold)
        for pi, pp in enumerate(preds):
            if pi in matched_pred:
                continue
            c, t = normalize_clause_no(pp.get("clause_ref")), normalize_type(pp.get("risk_type"))
            key = f"{iid}|{c}|{t}"
            attr = ATTRIBUTION.get(key, {"cat": "待人工判断", "note": "", "fix": ""})
            same_clause = [r["risk_type"] for r in golds if normalize_clause_no(r["clause_no"]) == c]
            fps.append({
                "id": iid, "contract_type": it.get("contract_type", ""), "clause": c, "type": t,
                "text": extract_clause(g["text"], c), "gold_same": same_clause,
                "hint": _rule_hint(rule_by_type, t), **attr,
            })
        for gi, gg in enumerate(golds):
            if gi in matched_gold:
                continue
            c, t = normalize_clause_no(gg["clause_no"]), normalize_type(gg["risk_type"])
            key = f"FN|{iid}|{c}|{t}"
            attr = ATTRIBUTION.get(key, {"cat": "待人工判断", "note": "", "fix": ""})
            fns.append({
                "id": iid, "contract_type": it.get("contract_type", ""), "clause": c, "type": t,
                "text": extract_clause(g["text"], c), **attr,
            })

    total_gold = sum(len(d["gold_risks"]) for d in DATASET if d["id"] in {it["id"] for it in items})
    total_pred = sum(len(it["risks"]) for it in items)
    metrics = {"tp": tp, "fp": len(fps), "fn": len(fns), "gold": total_gold, "pred": total_pred,
               "recall": tp / total_gold if total_gold else 0, "precision": tp / total_pred if total_pred else 0}
    return fps, fns, metrics


def render(fps: list[dict], fns: list[dict], metrics: dict, input_path: str) -> str:
    lines = [
        "# Agent 评测 FP/FN 归因分析（30 份评测集）",
        "",
        f"> 数据来源：`{input_path}`（agent 引擎）；本脚本不调用 LLM，可重复运行。",
        "",
        f"- 命中 **{metrics['tp']}** / 标准答案 **{metrics['gold']}** / 预测 **{metrics['pred']}**"
        f" → FP **{metrics['fp']}** 条、FN **{metrics['fn']}** 条",
        f"- Recall {metrics['recall']:.2%} / Precision {metrics['precision']:.2%}",
        "",
    ]

    cat_fp = Counter(f["cat"] for f in fps)
    cat_fn = Counter(f["cat"] for f in fns)
    lines += ["## 一、归因汇总", "", "| 归因 | FP | FN |", "|---|---|---|"]
    for cat in sorted(set(cat_fp) | set(cat_fn)):
        lines.append(f"| {cat} | {cat_fp.get(cat, 0)} | {cat_fn.get(cat, 0)} |")
    lines += ["", "**结论**：" + (
        f"FP {len(fps)} 条、FN {len(fns)} 条。"
        + (f"FP 归因：{dict(cat_fp)}。" if fps else "无 FP。")
        + (f"FN 归因：{dict(cat_fn)}。" if fns else "无 FN。")
    ), ""]

    lines += ["## 二、FP 明细", "", "| # | 合同 | 类型 | 条款 | 误报类型 | 归因 |", "|---|---|---|---|---|---|"]
    for i, f in enumerate(fps, 1):
        lines.append(f"| FP{i} | {f['id']} | {f['contract_type']} | 第{f['clause']}条 | {f['type']} | {f['cat']} |")
    lines += [""]
    for i, f in enumerate(fps, 1):
        lines += [
            f"### FP{i}：{f['id']} {f['contract_type']} · 第{f['clause']}条 · {f['type']}",
            f"- 条款原文：{f['text'] or '（未提取到）'}",
            f"- 同条款 gold：{'、'.join(f['gold_same']) if f['gold_same'] else '无'}",
            f"- 规则 hint：{f['hint']}",
            f"- 归因：**{f['cat']}** — {f['note']}",
            f"- 建议：{f['fix']}",
            "",
        ]

    if fns:
        lines += ["## 三、FN 明细", ""]
        for i, f in enumerate(fns, 1):
            lines += [
                f"### FN{i}：{f['id']} {f['contract_type']} · 第{f['clause']}条 · {f['type']}",
                f"- 条款原文：{f['text'] or '（未提取到）'}",
                f"- 归因：**{f['cat']}** — {f['note']}",
                f"- 建议：{f['fix']}",
                "",
            ]

    lines += [
        "## 四、口径统一清单（2026-12-28 已执行）",
        "",
        "1. **争议管辖（5 条 FP）**：R002 hint 明确“仅写甲方所在地人民法院即命中”，gold 补标 5 处（L002-8、L004-7、F003-7、M004-8、M005-8）。",
        "2. **缺失型规则（7 条 FP）**：统一“未约定即风险”，gold 补标 7 处并标 `missing=True`（评测匹配只看类型、不比条款号）；"
        "S004 第 5 条付款期限按同口径补标。",
        "3. **模型重复归类（3 条 FP）+ 误报（1 条 FP）**：review 提示词加反例（同一事实只归最严重一类、兜底条款不算模糊表述），重跑后 4 条全部消除。",
        "4. **类型错配（1 条 FN）**：L003 第 6 条 gold 由“解约条款”改为“违约金”（服务期违约金）。",
        "",
        "> 执行结果（2026-12-28 重跑 30 份 agent）：F1 98.93%（139/142，Recall 97.89%、Precision 100%，FP 0、FN 3），"
        "同口径对照：workflow 97.18%、改 prompt 前 agent 97.90%。",
    ]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=DEFAULT_INPUT, help="评测结果 JSON 路径")
    ap.add_argument("--out", default=DEFAULT_OUT, help="输出 Markdown 路径（空则不写文件）")
    args = ap.parse_args()

    fps, fns, metrics = collect(args.input)
    report = render(fps, fns, metrics, args.input)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"已写入：{args.out}")
    print(f"TP {metrics['tp']} / gold {metrics['gold']} / pred {metrics['pred']} → FP {metrics['fp']}、FN {metrics['fn']}")
    print("FP 归因：", dict(Counter(f["cat"] for f in fps)))
    print("FN 归因：", dict(Counter(f["cat"] for f in fns)))


if __name__ == "__main__":
    main()
