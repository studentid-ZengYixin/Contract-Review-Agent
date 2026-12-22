"""reflect 反思循环 + 条件边回归测试（pytest，不依赖 LLM）

重点回归：节点出错（state.error 存在）时，条件边必须走 report 结束，
不能因上一轮遗留的 needs_rework=True 无限回灌 split（LangGraph 递归上限死循环）。
"""
from app.agent.graph import _route_after_reflect
from app.agent.nodes.reflect import MAX_RETRY, reflect_node


def test_route_error_goes_report_even_if_needs_rework():
    state = {"needs_rework": True, "error": "条款切分失败"}
    assert _route_after_reflect(state) == "report"


def test_route_normal():
    assert _route_after_reflect({"needs_rework": True}) == "split"
    assert _route_after_reflect({"needs_rework": False}) == "report"
    assert _route_after_reflect({}) == "report"


def test_reflect_clears_needs_rework_on_error():
    out = reflect_node({"error": "boom", "needs_rework": True})
    assert out.get("needs_rework") is False


def test_reflect_max_retry_downgrade():
    state = {"clauses": [{"no": "1", "title": "a", "content": "b"}]}  # 1 条 < 3 → 质量不足
    # 第 1、2 次：回灌重做
    for i in range(MAX_RETRY):
        state.update(reflect_node(state))
        assert state["needs_rework"] is True
        assert state["review_attempts"] == i + 1
    # 第 3 次：超限 → 不再回灌，降级走 report
    state.update(reflect_node(state))
    assert state["needs_rework"] is False
    assert state["review_attempts"] == MAX_RETRY
