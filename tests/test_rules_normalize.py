"""合同类型归一化 + 规则过滤 + review 去重/分批 单元测试（pytest，不依赖 LLM）"""
from app.agent.nodes.review import batch_clause_texts, coerce_risk_type, dedupe_risks, fill_from_rule
from app.services.rules import (
    CONTRACT_TYPES,
    filter_applicable_rules,
    load_rules,
    normalize_contract_type,
    review_rule_view,
    rule_digest,
)


def test_normalize_contract_type():
    assert normalize_contract_type("劳动合同") == "劳动合同"
    assert normalize_contract_type(" 劳动 合同 ") == "劳动合同"   # 模型输出带空格
    assert normalize_contract_type("租房合同") == "房屋租赁合同"   # 别名
    assert normalize_contract_type("NDA") == "保密协议"          # 大小写别名
    assert normalize_contract_type("医疗美容合同") == "其他"      # 未知类型回退
    assert normalize_contract_type("") == "其他"
    assert normalize_contract_type("其他") == "其他"
    for t in CONTRACT_TYPES:
        assert normalize_contract_type(t) == t


def test_filter_rules_tolerates_whitespace():
    rules = load_rules()
    a = filter_applicable_rules(rules, "劳动合同")
    b = filter_applicable_rules(rules, " 劳动 合同 ")
    assert a and [r["rule_id"] for r in a] == [r["rule_id"] for r in b], "带空格类型丢失了专属规则"


def test_dedupe_risks():
    risks = [
        {"clause_ref": "第三条", "risk_type": "违约金过高", "confidence": 0.7, "level": "high"},
        {"clause_ref": "第 3 条", "risk_type": " 违约金过高 ", "confidence": 0.9, "level": "high"},
        {"clause_ref": "第三条", "risk_type": "预扣利息", "confidence": 0.8, "level": "high"},
    ]
    out = dedupe_risks(risks)
    assert len(out) == 2, f"重复风险未合并: {out}"
    kept = [r for r in out if r["risk_type"].strip() == "违约金过高"]
    assert len(kept) == 1 and kept[0]["confidence"] == 0.9, "应保留置信度更高的一条"


def test_coerce_risk_type():
    allowed = ["违约金", "解约条款", "保密条款", "争议管辖", "模糊表述"]
    assert coerce_risk_type("违约金", allowed) == "违约金"
    assert coerce_risk_type("违约金过高", allowed) == "违约金"        # 子串包含
    assert coerce_risk_type("提前解约权不对等", allowed) == "解约条款"  # 别名映射
    assert coerce_risk_type("保密期限缺失", allowed) == "保密条款"
    assert coerce_risk_type("提交甲方所在地法院管辖", allowed) == "争议管辖"
    assert coerce_risk_type("自定义新类型", allowed) == "自定义新类型"  # 无法收敛时保留原值
    assert coerce_risk_type("违约金", []) == "违约金"


def test_batch_clause_texts():
    clauses = [{"no": f"第{i}条", "title": "条款", "content": "内容" * 100} for i in range(1, 11)]
    batches = batch_clause_texts(clauses, max_chars=600, max_batches=4)
    assert 1 < len(batches) <= 4, f"分批数异常: {len(batches)}"
    # 所有条款都被覆盖且不重复
    joined = "\n".join(batches)
    for i in range(1, 11):
        assert joined.count(f"[第{i}条]") == 1, f"第{i}条缺失或重复"


def test_rule_digest_drops_heavy_fields():
    rules = load_rules()
    digest = rule_digest(rules)
    assert len(digest) == len(rules)
    assert set(digest[0].keys()) == {"rule_id", "rule_name", "risk_type", "match_hint"}
    # 精简后应显著短于完整规则 JSON（legal_basis / suggestion 占大头）
    import json
    assert len(json.dumps(digest, ensure_ascii=False)) < len(json.dumps(rules, ensure_ascii=False)) * 0.6


def test_review_rule_view_keeps_legal_basis_drops_suggestion():
    import json
    rules = load_rules()
    view = review_rule_view(rules)
    assert len(view) == len(rules)
    assert set(view[0].keys()) == {"rule_id", "rule_name", "risk_type", "level", "match_hint", "legal_basis"}
    assert len(json.dumps(view, ensure_ascii=False)) < len(json.dumps(rules, ensure_ascii=False)) * 0.8


def test_fill_from_rule_backfills_only_empty_fields():
    rules = load_rules()
    r001 = next(r for r in rules if r["rule_id"] == "R001")
    item = {"risk_type": "违约金", "legal_basis": "", "suggestion": "  "}
    out = fill_from_rule(item, rules)
    assert out["legal_basis"] == r001["legal_basis"]
    assert out["suggestion"] == r001["suggestion"]
    # 模型已填写时不覆盖
    item2 = {"risk_type": "违约金", "legal_basis": "模型写的依据", "suggestion": "模型写的建议"}
    out2 = fill_from_rule(item2, rules)
    assert out2["legal_basis"] == "模型写的依据" and out2["suggestion"] == "模型写的建议"
    # 规则库无对应类型时原样返回
    item3 = {"risk_type": "自定义类型", "legal_basis": "", "suggestion": ""}
    assert fill_from_rule(item3, rules)["legal_basis"] == ""
