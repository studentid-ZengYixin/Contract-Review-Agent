"""agent_compare 对比表生成测试（pytest，零费用）：判定线三分支 + 渲染内容"""
from evaluation.agent_compare import render, verdict


def _payload(engine, *, f1, recall, precision, tp, gold, pred, steps, tool_calls,
             llm_calls, cost, elapsed, fallback=0, errors=0):
    return {
        "engine": engine,
        "created_at": "2026-12-28T12:00:00",
        "metrics": {
            "recall": recall, "precision": precision, "f1": f1,
            "tp": tp, "total_gold": gold, "total_pred": pred,
            "avg_steps": steps, "avg_tool_calls": tool_calls, "avg_llm_calls": llm_calls,
            "avg_cost": cost, "avg_elapsed_ms": elapsed,
            "p50_elapsed_ms": round(elapsed * 0.9, 1), "p95_elapsed_ms": round(elapsed * 1.5, 1),
            "fallback_count": fallback, "fallback_rate": round(fallback / 30, 4), "error_count": errors,
        },
        "items": [],
    }


WORKFLOW = _payload("workflow", f1=0.9236, recall=0.9845, precision=0.8699, tp=127, gold=129, pred=146,
                    steps=8, tool_calls=0, llm_calls=5, cost=0.016, elapsed=12000)


def _agent(**overrides):
    base = dict(f1=0.92, recall=0.96, precision=0.88, tp=124, gold=129, pred=141,
                steps=9, tool_calls=10, llm_calls=13, cost=0.04, elapsed=20000)
    base.update(overrides)
    return _payload("agent", **base)


def test_verdict_switch_when_within_tolerance():
    assert "默认切 agent" in verdict(WORKFLOW, _agent())


def test_verdict_keep_workflow_when_drop_2_to_5pp():
    assert "workflow 保持默认" in verdict(WORKFLOW, _agent(f1=0.89, recall=0.93, precision=0.85))


def test_verdict_rollback_when_drop_over_5pp():
    assert "回滚" in verdict(WORKFLOW, _agent(f1=0.85, recall=0.90, precision=0.80))


def test_verdict_switch_blocked_by_cost_or_steps():
    # F1 达标但单份费用超过 ¥0.06 → 不切默认
    assert "workflow 保持默认" in verdict(WORKFLOW, _agent(cost=0.09))
    # F1 达标但平均步数超过 12 → 不切默认
    assert "workflow 保持默认" in verdict(WORKFLOW, _agent(steps=14))


def test_render_table_and_discipline():
    md = render(WORKFLOW, _agent(fallback=2))
    assert "| 指标 | workflow | agent |" in md
    assert "| F1 | 92.36% | 92.00% | -0.36pp |" in md
    assert "2 份（6.7%）" in md
    assert "首次跑出的结果不许改" in md
    assert "默认切 agent" in md
