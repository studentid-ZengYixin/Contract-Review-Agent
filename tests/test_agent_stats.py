"""Agent 轨迹统计测试（纯内存构造，零费用）"""
import json

from evaluation import agent_stats


def _step(n: int, tools: list[str]) -> dict:
    return {"node_name": f"agent_step_{n}", "detail": json.dumps({"tool_calls": [{"name": t} for t in tools]})}


def test_summarize_agent_traces():
    traces = {
        "t1": [
            _step(1, ["read_contract"]),
            _step(2, ["save_report"]),
            {"node_name": "final", "detail": json.dumps(
                {"engine": "agent", "error": "", "elapsed_ms": 1000, "usage": {"estimated_cost": 0.02}})},
        ],
        "t2": [{"node_name": "parse", "detail": ""}],
    }
    s = agent_stats.summarize(traces)
    assert s["agent_traces"] == 1 and s["total_traces"] == 2
    assert s["engines"] == {"agent": 1}
    assert s["avg_steps"] == 2 and s["cost_total"] == 0.02
    assert s["fallback"] == 0 and s["errors"] == 0
    assert s["sequences"][0]["tools"] == "read_contract > save_report"


def test_summarize_fallback_and_errors():
    traces = {
        "t3": [
            _step(1, ["read_contract"]),
            {"node_name": "final", "detail": json.dumps(
                {"engine": "agent_fallback", "error": "", "elapsed_ms": 500, "usage": {"estimated_cost": 0.01}})},
        ],
    }
    s = agent_stats.summarize(traces)
    assert s["fallback"] == 1 and s["errors"] == 0
    assert "1 次" in agent_stats.render(s)
