"""评测匹配口径测试：缺失型风险（未约定）只看类型不看条款号，普通风险仍要求条款号一致"""
from evaluation.eval import match


def test_missing_gold_matches_type_regardless_of_clause():
    gold = {"clause_no": "1", "risk_type": "维修责任", "missing": True}
    assert match({"clause_ref": "全文（未约定）", "risk_type": "维修责任"}, gold)
    assert match({"clause_ref": "第八条", "risk_type": "维修责任"}, gold)
    assert not match({"clause_ref": "全文（未约定）", "risk_type": "转租装修"}, gold)


def test_normal_gold_still_requires_clause():
    gold = {"clause_no": "4", "risk_type": "押金定金"}
    assert match({"clause_ref": "第四条", "risk_type": "押金定金"}, gold)
    assert not match({"clause_ref": "第五条", "risk_type": "押金定金"}, gold)
