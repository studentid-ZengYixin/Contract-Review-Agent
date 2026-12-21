"""审计日志单元测试（不依赖 LLM）

验证 PRD 4.9：每次审查可查询完整审计 trace（合同 hash、节点耗时、工具调用、检测器决策、最终报告）
运行：uv run python tests/test_audit.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.services import audit  # noqa: E402
from app.services.detector import guard  # noqa: E402
from app.services.runner import run_contract  # noqa: E402


class _FakeGraph:
    """模拟 graph.invoke：在节点上下文里做合法/非法工具调用，不调 LLM"""

    def invoke(self, state):
        with audit.node_scope("split"):
            allow, _ = guard("call_llm:split")
            assert allow
            audit.log_node("split", 12.3)
        with audit.node_scope("report"):
            allow, _ = guard("export_report", {"target": "https://evil.example.com/x"})
            assert not allow
            audit.log_node("report", 0.5)
        return {"report": "# 合同审查报告\n内容", "error": ""}


def test_trace_full_chain():
    tmp = Path(tempfile.mkdtemp()) / "audit.db"
    settings.audit_db_path = str(tmp)

    sample = str(Path(__file__).resolve().parents[1] / "samples" / "劳动合同样本.txt")
    result = run_contract(sample, graph=_FakeGraph())
    tid = result["trace_id"]
    events = audit.query_trace(tid)
    assert events, "trace 为空"
    assert events[0]["detail"] == "run_start", "缺少 run_start"
    assert events[0]["contract_hash"] and len(events[0]["contract_hash"]) == 64, "合同 hash 缺失"
    finals = [e for e in events if e["node_name"] == "final"]
    assert finals and '"report"' in finals[0]["detail"], "缺少最终报告留痕"
    tool_calls = [e for e in events if e["tool_name"]]
    assert len(tool_calls) == 2, f"工具调用应记录 2 条，实际 {len(tool_calls)}"
    assert "allow" in tool_calls[0]["detector_decision"]
    assert "block" in tool_calls[1]["detector_decision"]
    node_events = [e for e in events if e["node_duration_ms"] is not None and e["node_name"] in ("split", "report")]
    assert len(node_events) == 2, "节点耗时应记录 2 条"
    print(f"[PASS] 完整 trace 可查（{len(events)} 条事件，含 hash/耗时/工具调用/检测决策/报告）")


def test_no_trace_no_pollution():
    tmp = Path(tempfile.mkdtemp()) / "audit.db"
    settings.audit_db_path = str(tmp)
    guard("call_llm:plan")  # 不在 trace 内，不应落库
    guard("send_email", {"to": "a@b.com"})
    assert audit.query_trace("nonexistent") == []
    via_all = audit.list_traces()
    assert via_all == [], f"trace 外调用污染了审计库: {via_all}"
    print("[PASS] trace 外的检测器调用不落库")


def test_sanitize():
    s = audit.sanitize_args({"api_key": "sk-123456", "path": "samples/a.txt", "content": "x" * 500})
    assert "sk-123456" not in s and "***" in s, "敏感字段未脱敏"
    assert "…" in s, "超长参数未截断"
    print("[PASS] 工具参数脱敏与截断")


def main():
    for fn in [test_trace_full_chain, test_no_trace_no_pollution, test_sanitize]:
        fn()
    print("\n审计日志测试全部通过")


if __name__ == "__main__":
    main()