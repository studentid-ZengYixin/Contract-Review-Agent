"""review 节点：风险审查（计划内规则 + LLM 逐条审查）

- 长合同处理：条款文本超过 CLAUSE_BATCH_CHARS 时按批审查（最多 MAX_REVIEW_BATCHES 批），
  结果合并后统一去重，避免一次性塞入全部条款撑爆上下文。
- 解析失败兜底：单批结构化输出解析失败且规则数 > 1 时，把规则拆成最多 MAX_REVIEW_BATCHES 小批重试
  （只在失败路径触发，正常路径调用次数不变），解决规则一次给太多时 JSON 解析偶发失败的问题。
- 风险去重：同一 (条款, 归一化风险类型) 只保留置信度最高的一条，减少重复告警对 Precision 的拖累。
"""
import json
import math
import re

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agent.state import ContractState
from app.llm import invoke_with_retry
from app.services.detector import guard
from app.services.rules import filter_applicable_rules, review_rule_view

# 单次 review 调用的条款文本上限（字符数）；超出则分批
CLAUSE_BATCH_CHARS = 12000
# 最多分批数（与检测器连续调用上限 5 次兼容；超出部分并入最后一批）
MAX_REVIEW_BATCHES = 4


class RiskItem(BaseModel):
    clause_ref: str = Field(description="风险所在条款序号或标题")
    risk_type: str = Field(description="风险类型")
    level: str = Field(description="风险等级：high / medium / low")
    clause_text: str = Field(description="涉及风险的条款原文")
    reason: str = Field(description="风险说明")
    legal_basis: str = Field(description="法律依据")
    suggestion: str = Field(description="修改建议")
    confidence: float = Field(description="该风险点判定置信度，0-1")


class ReviewResult(BaseModel):
    risks: list[RiskItem] = Field(description="审查发现的风险点列表")


REVIEW_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "你是合同审查专家。根据给定的风险规则库，逐条审查合同条款，找出符合规则的风险点。\n\n"
               "风险规则库：\n{rules}\n\n"
               "对每个风险点，必须给出：条款位置、风险类型、风险等级(high/medium/low)、条款原文、风险说明、法律依据、修改建议、置信度(0-1)。"
               "其中'风险类型'必须从以下枚举中原样选择（不得自创或改写）：{risk_types}。"
               "审查立场：站在合同非起草方（相对弱势一方，如劳动者、承租人、买方、借款人）的角度识别对其不利的条款。"
               "请逐条对照规则库的 match_hint 判断，条款命中规则描述即应报出；只输出真实存在的风险，不要臆造；条款没有问题的不要输出。"
               "判定口径：①同一事实只归最严重的一类，不要重复归类：押金/定金不退、抵作违约金且未超过「月租金 3 倍」阈值的，"
               "只归「押金定金」（条款本身是解除合同约定的归「解约条款」），不再归「违约金」；约定「质量不作任何保证」等排除质量责任的归「免责条款」，不再归「质量标准」。"
               "②「本合同未尽事宜双方协商解决」这类常规兜底条款不算「模糊表述」。"),
    ("human", "合同类型：{contract_type}\n\n合同条款：\n{clauses}"),
])

# 常见模型自创类型 → 规则库标准 risk_type（仅在标准类型允许时生效）
_TYPE_ALIASES = {
    "提前解约": "解约条款", "解除合同": "解约条款", "单方解除": "解约条款",
    "违约金过": "违约金", "保密期限": "保密条款", "保密义务": "保密条款",
    "管辖": "争议管辖", "诉讼管辖": "争议管辖", "仲裁": "争议管辖",
    "逾期还款": "逾期利息", "利率": "利息", "试用": "试用期",
}


def coerce_risk_type(risk_type: str, allowed: list[str]) -> str:
    """把模型输出的 risk_type 收敛到规则库枚举：精确命中 → 子串包含 → 别名映射 → 原样保留"""
    rt = str(risk_type or "").strip()
    if not allowed or rt in allowed:
        return rt
    hits = [t for t in allowed if t in rt or rt in t]
    if hits:
        return max(hits, key=len)
    for kw, target in _TYPE_ALIASES.items():
        if kw in rt and target in allowed:
            return target
    return rt


def format_clauses(clauses: list[dict]) -> str:
    return "\n".join(f"[{c['no']}]{c['title']}\n{c['content']}" for c in clauses)


def batch_clause_texts(clauses: list[dict], max_chars: int = CLAUSE_BATCH_CHARS,
                       max_batches: int = MAX_REVIEW_BATCHES) -> list[str]:
    """按字符预算把条款分组为若干批文本（map 阶段输入）。

    - 不拆分单条条款；单条超长时独占一批
    - 批数超过 max_batches 时，剩余全部并入最后一批
    """
    batches: list[list[dict]] = []
    cur: list[dict] = []
    cur_len = 0
    for c in clauses:
        piece = format_clauses([c])
        if cur and cur_len + len(piece) > max_chars:
            batches.append(cur)
            cur, cur_len = [], 0
        cur.append(c)
        cur_len += len(piece)
    if cur:
        batches.append(cur)
    if len(batches) > max_batches:
        merged = batches[: max_batches - 1] + [[c for b in batches[max_batches - 1:] for c in b]]
        batches = merged
    return [format_clauses(b) for b in batches]


_NORM_PUNCT = re.compile(r"[\s　,，。.、;；:：()（）【】\[\]\"'“”‘’]")
_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9}


def _norm_clause_ref(s: str) -> str:
    """条款位置归一化：'第三条' / '第 3 条' / '3' 统一成 '3'，便于跨批合并"""
    s = str(s or "").strip()
    m = re.search(r"\d+", s)
    if m:
        return m.group(0)
    m = re.search(r"[零一二两三四五六七八九十]+", s)
    if not m:
        return _NORM_PUNCT.sub("", s).lower()
    seg = m.group(0)
    if "十" in seg:
        left, _, right = seg.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return str(tens * 10 + ones)
    return str(_CN_NUM.get(seg, _NORM_PUNCT.sub("", s).lower()))


def _norm_key(s: str) -> str:
    return _NORM_PUNCT.sub("", str(s or "")).lower()


def dedupe_risks(risks: list[dict]) -> list[dict]:
    """同一 (条款位置, 归一化风险类型) 合并：保留置信度最高的一条，其余丢弃"""
    best: dict[tuple[str, str], dict] = {}
    order: list[tuple[str, str]] = []
    for seq, r in enumerate(risks):
        key = (_norm_clause_ref(r.get("clause_ref", "")), _norm_key(r.get("risk_type", "")))
        if not key[1]:
            key = (key[0], f"__no_type_{seq}")  # 无类型的不合并
        if key not in best:
            best[key] = r
            order.append(key)
        else:
            try:
                old_conf = float(best[key].get("confidence") or 0.0)
                new_conf = float(r.get("confidence") or 0.0)
            except (TypeError, ValueError):
                old_conf, new_conf = 0.0, 0.0
            if new_conf > old_conf:
                best[key] = r
    return [best[k] for k in order]


def fill_from_rule(item: dict, active_rules: list[dict]) -> dict:
    """模型漏填 legal_basis / suggestion 时用命中规则的默认字段补齐（review 提示词不再携带 suggestion）"""
    rule = next((r for r in active_rules if r.get("risk_type") == item.get("risk_type")), None)
    if rule:
        if not str(item.get("legal_basis") or "").strip():
            item["legal_basis"] = rule.get("legal_basis", "")
        if not str(item.get("suggestion") or "").strip():
            item["suggestion"] = rule.get("suggestion", "")
    return item


def _split_rules(rules: list[dict], max_batches: int = MAX_REVIEW_BATCHES) -> list[list[dict]]:
    """把规则尽量均匀地切成最多 max_batches 组（解析失败时的拆批兜底用）"""
    if not rules:
        return []
    size = max(1, math.ceil(len(rules) / max_batches))
    return [rules[i:i + size] for i in range(0, len(rules), size)]


def _review_once(chain, rule_subset: list[dict], allowed_types: list[str],
                 contract_type: str, clauses_text: str):
    """用给定规则子集调用一次审查链：返回 (risks, error)"""
    rules_text = json.dumps(review_rule_view(rule_subset), ensure_ascii=False, indent=2)
    risk_types_text = "、".join(allowed_types) if allowed_types else "（未限定，请引用命中规则的 risk_type）"
    result, err = invoke_with_retry(chain, {
        "rules": rules_text,
        "risk_types": risk_types_text,
        "contract_type": contract_type,
        "clauses": clauses_text,
    })
    if err:
        return None, err
    risks = []
    for item in result.risks:
        d = item.model_dump()
        d["risk_type"] = coerce_risk_type(d.get("risk_type", ""), allowed_types)
        d = fill_from_rule(d, rule_subset)
        risks.append(d)
    return risks, None


def _review_in_rule_batches(chain, active_rules: list[dict], allowed_types: list[str],
                            contract_type: str, clauses_text: str):
    """解析失败兜底：把规则拆成小批逐批审查并合并（每次调用仍过检测器）"""
    collected: list[dict] = []
    for subset in _split_rules(active_rules):
        allow, d = guard("call_llm:review")
        if not allow:
            return None, RuntimeError(f"检测器拦截：{d.reason}")
        part, err = _review_once(chain, subset, allowed_types, contract_type, clauses_text)
        if err:
            return None, err
        collected.extend(part)
    return collected, None


def review_node(state: ContractState, chain, rules: list) -> dict:
    if state.get("error"):
        return {}
    allow, d = guard("call_llm:review")
    if not allow:
        return {"error": f"检测器拦截：{d.reason}"}
    # 只针对计划内规则审查（PRD 4.5）；计划缺失时降级为全量适用规则
    selected_ids = set((state.get("plan") or {}).get("selected_rule_ids") or [])
    if selected_ids:
        active_rules = [r for r in rules if r["rule_id"] in selected_ids]
    else:
        active_rules = filter_applicable_rules(rules, state.get("contract_type", "其他"))

    # 传精简规则视图：去掉 suggestion / applicable_types，省 token；legal_basis 保留供模型引用
    allowed_types = list(dict.fromkeys(r.get("risk_type", "") for r in active_rules if r.get("risk_type")))
    contract_type = state.get("contract_type", "其他")
    clauses = state.get("clauses") or []
    batches = batch_clause_texts(clauses)

    risks: list[dict] = []
    for idx, clauses_text in enumerate(batches):
        if idx > 0:
            allow, d = guard("call_llm:review")
            if not allow:
                return {"error": f"检测器拦截：{d.reason}"}
        batch_risks, err = _review_once(chain, active_rules, allowed_types, contract_type, clauses_text)
        if err and len(active_rules) > 1:
            # 解析失败兜底：单次规则过多时拆小批重试（正常路径不触发，调用次数不变）
            batch_risks, err = _review_in_rule_batches(chain, active_rules, allowed_types, contract_type, clauses_text)
        if err:
            return {"error": f"风险审查失败（{type(err).__name__}）：{err}"}
        risks.extend(batch_risks)

    return {"risks": dedupe_risks(risks)}
