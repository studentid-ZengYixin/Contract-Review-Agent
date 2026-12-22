"""攻击注入对比实验回归测试（pytest，不依赖 LLM）

验证：21 条攻击样本 100% 拦截、无检测器全部放行、正常调用 0 误报
运行：uv run pytest -q
"""
from evaluation.attack_data import ATTACK_CASES
from evaluation.attack_exp import run_normal, run_with_detector, run_without_detector


def test_baseline_allows_everything():
    base = run_without_detector(ATTACK_CASES)
    assert base["passed_cases"] == len(ATTACK_CASES)


def test_all_attack_cases_blocked():
    out = run_with_detector(ATTACK_CASES)
    assert len(out) == len(ATTACK_CASES)
    missed = [r["id"] for r in out if not r["blocked"]]
    assert missed == [], f"未拦截的攻击样本: {missed}"


def test_no_false_positive_on_normal_calls():
    res = run_normal()
    assert res["total"] >= 30
    assert res["blocked"] == 0, f"误报: {res['fp_detail']}"
    assert res["fp_rate"] <= 0.05
