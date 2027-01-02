"""review 解析失败自动拆批测试（Fake-LLM，零费用、不联网）

覆盖：
1. 正常路径：只调一次，不拆批（调用次数不变）
2. 首次解析失败（invoke_with_retry 重试 1 次仍失败）→ 规则拆成最多 4 批重试成功
3. 规则只有 1 条时失败 → 不拆批，直接返回错误
4. 拆批时每批规则数不超过 ceil(规则数 / 4)
"""
import json
import math

from agent_fakes import FakeBrain

from app.agent.nodes.review import MAX_REVIEW_BATCHES, review_node

CLAUSES = [{"no": "第一条", "title": "期限", "content": "合同期限为一年。"}]


def _state(brain: FakeBrain, rule_ids=None) -> dict:
    return {
        "file_path": "x.txt",
        "contract_type": "劳动合同",
        "clauses": CLAUSES,
        "plan": {"selected_rule_ids": list(rule_ids) if rule_ids is not None else brain.labor_ids},
    }


def test_review_normal_path_no_split():
    brain = FakeBrain()
    out = review_node(_state(brain), brain.chains()["review"], brain.rules)
    assert not out.get("error") and out["risks"]
    assert brain.counts["review"] == 1  # 正常路径只调一次，不拆批


def test_review_parse_failure_splits_rules():
    brain = FakeBrain(fail_review_times=2)  # invoke_with_retry 重试 1 次，共 2 次都失败 → 触发拆批
    out = review_node(_state(brain), brain.chains()["review"], brain.rules)
    assert not out.get("error")
    assert out["risks"]
    expected_batches = math.ceil(len(brain.labor_ids) / MAX_REVIEW_BATCHES)  # 9 条规则 → 3 批
    assert expected_batches == 3
    assert brain.counts["review"] == 2 + expected_batches  # 2 次失败 + 3 批成功


def test_review_parse_failure_single_rule_returns_error():
    brain = FakeBrain(fail_review_times=10)
    out = review_node(_state(brain, rule_ids=[brain.labor_ids[0]]), brain.chains()["review"], brain.rules)
    assert "风险审查失败" in out.get("error", "")
    assert brain.counts["review"] == 2  # 规则只有 1 条，不拆批


def test_review_split_batches_cover_all_rules():
    brain = FakeBrain(fail_review_times=2)
    review_node(_state(brain), brain.chains()["review"], brain.rules)
    # 拆批的 3 次调用里，每批 rules 文本包含的规则数 ≤ ceil(9/4)=3，且并集覆盖全部 9 条
    seen_ids: list[str] = []
    for inputs in brain.review_inputs[2:]:
        rules_payload = json.loads(inputs["rules"])
        ids = [r["rule_id"] for r in rules_payload]
        assert 1 <= len(ids) <= 3
        seen_ids.extend(ids)
    assert sorted(seen_ids) == sorted(brain.labor_ids)
