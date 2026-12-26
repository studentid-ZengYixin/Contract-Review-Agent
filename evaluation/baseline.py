"""基线对照实验：单次直出（no-agent）vs 完整 Agent 流水线

目的：回答「是不是套个 prompt 就行」——同一批 30 份评测集、同一规则库、同一匹配口径，
比较「单次调用 LLM 直接输出全部风险点」与「8 节点 Agent 流水线」的差距。

基线配置：
- 不做 intent / plan / split / extract / reflect：把合同全文 + 该合同类型的适用规则一次送进 LLM
- 输出沿用 ReviewResult schema（与 Agent 的 review 节点一致），不做事后类型归一化（保留模型原始输出）

用法：
    uv run python -m evaluation.baseline                      # 跑全量 30 份（调 LLM，有少量费用）
    uv run python -m evaluation.baseline --limit 5            # 只跑前 5 份（调试）
    uv run python -m evaluation.baseline --cache evaluation/results/baseline_predictions.json
    uv run python -m evaluation.baseline --refresh            # 忽略缓存重新跑
    uv run python -m evaluation.baseline --save               # 存档 Markdown 对照报告
"""
import argparse
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from langchain_core.prompts import ChatPromptTemplate

from evaluation.dataset import DATASET
from evaluation.eval import match

RESULTS_DIR = Path(__file__).resolve().parent / "results"
DEFAULT_CACHE = RESULTS_DIR / "baseline_predictions.json"
DEFAULT_AGENT_CACHE = RESULTS_DIR / "predictions.json"

BASELINE_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "你是合同审查专家。请根据给定的风险规则库，通读整份合同并找出符合规则的风险点。\n\n"
     "风险规则库：\n{rules}\n\n"
     "其中「风险类型」必须从以下枚举中原样选择（不得自创或改写）：{risk_types}。"
     "对每个风险点输出：条款位置(clause_ref，使用合同中的条款序号，如'第三条')、风险类型、"
     "风险等级(high/medium/low)、条款原文、风险说明、法律依据、修改建议、置信度(0-1)。"
     "只输出真实存在的风险，不要臆造；条款没有问题的不要输出。"),
    ("human", "合同类型：{contract_type}\n\n合同全文：\n{text}"),
])


def run_predictions(limit: int | None = None) -> tuple[dict, dict]:
    """跑基线（单次直出）预测，返回 (predictions, usage)"""
    from app.agent.nodes.review import ReviewResult
    from app.llm import get_llm, invoke_with_retry, structured_chain
    from app.services.rules import filter_applicable_rules, load_rules
    from app.services.usage import usage_scope

    chain = structured_chain(BASELINE_PROMPT, ReviewResult, get_llm())
    rules = load_rules()
    items = DATASET if limit is None else DATASET[:limit]
    out: dict = {}
    with usage_scope() as tracker:
        for item in items:
            ctype = item.get("contract_type", "其他")
            active = filter_applicable_rules(rules, ctype)
            risk_types = "、".join(dict.fromkeys(r.get("risk_type", "") for r in active if r.get("risk_type")))
            result, err = invoke_with_retry(chain, {
                "rules": json.dumps(active, ensure_ascii=False, separators=(",", ":")),
                "risk_types": risk_types,
                "contract_type": ctype,
                "text": item["text"],
            })
            if err:
                out[item["id"]] = {"contract_type": ctype, "error": f"{type(err).__name__}: {err}", "risks": []}
            else:
                out[item["id"]] = {"contract_type": ctype, "error": "", "risks": [r.model_dump() for r in result.risks]}
            print(f"  done {item['id']}  preds={len(out[item['id']]['risks'])}  err={bool(out[item['id']]['error'])}")
        usage = tracker.summary()
    return out, usage


def score(preds: dict, items: list) -> dict:
    """与 evaluation.eval 相同的条款级匹配口径（条款号归一化相等 + 风险类型相等/互相包含）"""
    tp = total_gold = total_pred = errors = 0
    by_type = defaultdict(lambda: {"gold": 0, "pred": 0, "tp": 0})
    for item in items:
        ctype = item.get("contract_type", "?")
        p = preds.get(item["id"], {})
        golds = item["gold_risks"]
        if p.get("error"):
            errors += 1
            total_gold += len(golds)
            by_type[ctype]["gold"] += len(golds)
            continue
        preds_i = p.get("risks", [])
        matched_gold, matched_pred = set(), set()
        for gi, g in enumerate(golds):
            for pi, pr in enumerate(preds_i):
                if pi in matched_pred:
                    continue
                if match(pr, g):
                    matched_gold.add(gi)
                    matched_pred.add(pi)
                    break
        tp += len(matched_gold)
        total_gold += len(golds)
        total_pred += len(preds_i)
        by_type[ctype]["gold"] += len(golds)
        by_type[ctype]["pred"] += len(preds_i)
        by_type[ctype]["tp"] += len(matched_gold)
    recall = tp / total_gold if total_gold else 0.0
    precision = tp / total_pred if total_pred else 0.0
    f1 = 2 * recall * precision / (recall + precision) if (recall + precision) else 0.0
    return {"tp": tp, "total_gold": total_gold, "total_pred": total_pred,
            "recall": recall, "precision": precision, "f1": f1,
            "errors": errors, "by_type": dict(by_type)}


def _avg_preds(res: dict, n: int) -> float:
    return res["total_pred"] / n if n else 0.0


def render_markdown(base_res: dict, agent_res: dict, usage: dict, n: int) -> str:
    lines = [
        "# 基线对照报告：单次直出 vs 完整 Agent 流水线",
        "",
        f"- 日期：{date.today().isoformat()}；样本：{n} 份评测合同（与主评测集一致）",
        "- 口径：条款号归一化相等 + 风险类型相等/互相包含（与 `evaluation/eval.py` 相同）",
        "- 基线：不做 intent / plan / split / extract / reflect，合同全文 + 适用规则一次送 LLM，"
        "沿用 ReviewResult schema，不做类型归一化",
        "",
        "## 指标对照",
        "",
        "| 配置 | LLM 调用/份 | Recall | Precision | F1 | 平均预测数/份 |",
        "|---|---|---|---|---|---|",
        f"| 单次直出（no-agent 基线） | 1 | {base_res['recall']:.2%} | {base_res['precision']:.2%} | "
        f"{base_res['f1']:.2%} | {_avg_preds(base_res, n):.1f} |",
        f"| 完整 Agent（8 节点流水线） | 5 | {agent_res['recall']:.2%} | {agent_res['precision']:.2%} | "
        f"{agent_res['f1']:.2%} | {_avg_preds(agent_res, n):.1f} |",
        "",
        f"差值（Agent − 基线）：ΔRecall {agent_res['recall'] - base_res['recall']:+.2%}，"
        f"ΔPrecision {agent_res['precision'] - base_res['precision']:+.2%}，ΔF1 {agent_res['f1'] - base_res['f1']:+.2%}",
        "",
    ]
    if usage:
        lines += [
            "## 基线的 token 与费用（本机实测）",
            "",
            f"- LLM 调用 {usage.get('calls', 0)} 次；输入 {usage.get('prompt_tokens', 0)} tokens"
            f"（缓存命中 {usage.get('cached_tokens', 0)}），输出 {usage.get('completion_tokens', 0)} tokens",
            f"- 合计估算费用 ¥{usage.get('estimated_cost', 0):.4f}；"
            f"单份合同约 ¥{usage.get('estimated_cost', 0) / max(1, n):.4f}",
            "",
        ]
    types = list(agent_res["by_type"].keys())
    lines += ["## 按合同类型（Recall）", "", "| 合同类型 | 基线 Recall | Agent Recall |", "|---|---|---|"]
    for t in types:
        b = base_res["by_type"].get(t, {"gold": 0, "tp": 0})
        a = agent_res["by_type"].get(t, {"gold": 0, "tp": 0})
        br = b["tp"] / b["gold"] if b["gold"] else 0.0
        ar = a["tp"] / a["gold"] if a["gold"] else 0.0
        lines.append(f"| {t} | {br:.1%} | {ar:.1%} |")
    lines += [
        "",
        "> 说明：基线在同一 30 份评测集上运行，样本量有限，且评测集与规则库同源；"
        "对照目的是说明「多步流水线 vs 单次直出」的差异来源，不构成对任意真实合同的精度承诺。",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="只跑前 N 份（调试用）")
    ap.add_argument("--cache", default=str(DEFAULT_CACHE), help="基线预测缓存路径")
    ap.add_argument("--refresh", action="store_true", help="忽略缓存重新调 LLM")
    ap.add_argument("--agent-cache", default=str(DEFAULT_AGENT_CACHE), help="Agent 预测缓存（用于对照）")
    ap.add_argument("--save", action="store_true", help="存档 Markdown 报告到 evaluation/results/")
    args = ap.parse_args()

    items = DATASET if args.limit is None else DATASET[:args.limit]
    cache = Path(args.cache)
    meta_path = cache.with_name(cache.stem + "_meta.json")
    usage: dict = {}
    if cache.exists() and not args.refresh and args.limit is None:
        preds = json.loads(cache.read_text(encoding="utf-8"))
        if meta_path.exists():
            usage = json.loads(meta_path.read_text(encoding="utf-8")).get("usage", {})
    else:
        preds, usage = run_predictions(args.limit)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(preds, ensure_ascii=False, indent=1), encoding="utf-8")
        meta_path.write_text(json.dumps({"usage": usage, "n": len(items)}, ensure_ascii=False, indent=1),
                             encoding="utf-8")
        print("已写入基线缓存:", cache)

    base_res = score(preds, items)
    print(f"[基线] Recall={base_res['recall']:.2%}  Precision={base_res['precision']:.2%}  F1={base_res['f1']:.2%}")

    agent_res = None
    agent_cache = Path(args.agent_cache)
    if agent_cache.exists():
        agent_preds = json.loads(agent_cache.read_text(encoding="utf-8"))
        agent_res = score(agent_preds, items)
        print(f"[Agent] Recall={agent_res['recall']:.2%}  Precision={agent_res['precision']:.2%}  "
              f"F1={agent_res['f1']:.2%}")
        print(f"[差值] ΔRecall {agent_res['recall'] - base_res['recall']:+.2%}  "
              f"ΔPrecision {agent_res['precision'] - base_res['precision']:+.2%}  "
              f"ΔF1 {agent_res['f1'] - base_res['f1']:+.2%}")
    else:
        print("未找到 Agent 预测缓存，跳过对照:", agent_cache)

    if args.save and agent_res is not None:
        out = RESULTS_DIR / f"baseline_compare_{date.today().isoformat()}.md"
        out.write_text(render_markdown(base_res, agent_res, usage, len(items)), encoding="utf-8")
        print("已写入报告:", out)


if __name__ == "__main__":
    main()
