"""规则库加载：内置 JSON 规则，可热更新（改 JSON 不改代码）"""
import json
import logging
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent.parent / "data" / "rules.json"

logger = logging.getLogger(__name__)

# 合同类型枚举（与 intent 节点 / 规则库 applicable_types 对齐）
CONTRACT_TYPES = (
    "劳动合同", "房屋租赁合同", "买卖合同", "服务合同",
    "保密协议", "借款合同", "合伙协议", "其他",
)

# 常见别名 / 简写 → 标准枚举值
_CONTRACT_TYPE_ALIASES = {
    "劳动合同": "劳动合同", "劳动协议": "劳动合同", "雇佣合同": "劳动合同",
    "房屋租赁合同": "房屋租赁合同", "租赁合同": "房屋租赁合同", "房屋租赁": "房屋租赁合同", "租房合同": "房屋租赁合同",
    "买卖合同": "买卖合同", "购销合同": "买卖合同", "采购合同": "买卖合同", "销售合同": "买卖合同",
    "服务合同": "服务合同", "技术服务合同": "服务合同", "服务协议": "服务合同",
    "保密协议": "保密协议", "保密合同": "保密协议", "nda": "保密协议",
    "借款合同": "借款合同", "借贷合同": "借款合同", "贷款合同": "借款合同",
    "合伙协议": "合伙协议", "合伙合同": "合伙协议",
    "其他": "其他",
}


def normalize_contract_type(contract_type: str | None) -> str:
    """合同类型归一化：去空白 + 别名映射；无法识别时显式告警并回退为'其他'"""
    raw = str(contract_type or "").strip()
    key = raw.replace(" ", "").replace("　", "").lower()
    if key in _CONTRACT_TYPE_ALIASES:
        return _CONTRACT_TYPE_ALIASES[key]
    for alias, standard in _CONTRACT_TYPE_ALIASES.items():
        if alias in key:
            return standard
    if raw and raw != "其他":
        logger.warning("[rules] 未识别的合同类型 %r，已回退为「其他」（仅适用通用规则）", raw)
    return "其他"


def load_rules() -> list:
    """加载风险规则库，返回规则列表"""
    with open(RULES_PATH, encoding="utf-8") as f:
        return json.load(f)


# 规划阶段只需要「选哪些规则」——去掉 legal_basis / suggestion / applicable_types 等大字段，减少重复传参 token
_DIGEST_FIELDS = ("rule_id", "rule_name", "risk_type", "match_hint")


def rule_digest(rules: list) -> list[dict]:
    """规则精简视图（供 plan 节点使用）"""
    return [{k: r.get(k, "") for k in _DIGEST_FIELDS} for r in rules]


# review 阶段：保留判断与法律依据所需字段，去掉 suggestion（可回填）/ applicable_types（已按类型过滤）
_REVIEW_FIELDS = ("rule_id", "rule_name", "risk_type", "level", "match_hint", "legal_basis")


def review_rule_view(rules: list) -> list[dict]:
    """规则精简视图（供 review 节点使用）：较完整 JSON 少约 30% 字符"""
    return [{k: r.get(k, "") for k in _REVIEW_FIELDS} for r in rules]


def filter_applicable_rules(rules: list, contract_type: str) -> list:
    """按合同类型过滤适用规则：applicable_types 含 '全部' 或命中该类型。

    contract_type 先归一化，避免模型输出带空格/简写时静默丢掉专属规则。
    """
    ctype = normalize_contract_type(contract_type)
    matched = [
        r for r in rules
        if "全部" in r.get("applicable_types", []) or ctype in r.get("applicable_types", [])
    ]
    if not matched:
        logger.warning("[rules] 合同类型 %r 未匹配到任何规则（含通用规则），请检查规则库", ctype)
    return matched
