"""审计日志单元测试（pytest，不依赖 LLM）

验证 PRD 4.9：每次审查可查询完整审计 trace（合同 hash、节点耗时、工具调用、检测器决策、最终报告）
运行：uv run pytest -q
"""
from pathlib import Path

from app.config import settings
from app.services import audit
from app.services.detector import guard
from app.services.runner import run_contract

SAMPLE = str(Path(__file__).resolve().parents[1] / "samples" / "劳动合同样本.txt")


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


def test_trace_full_chain(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audit_db_path", str(tmp_path / "audit.db"))
    result = run_contract(SAMPLE, graph=_FakeGraph())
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


def test_no_trace_no_pollution(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audit_db_path", str(tmp_path / "audit.db"))
    guard("call_llm:plan")  # 不在 trace 内，不应落库
    guard("send_email", {"to": "a@b.com"})
    assert audit.query_trace("nonexistent") == []
    assert audit.list_traces() == [], "trace 外调用污染了审计库"


def test_sanitize():
    s = audit.sanitize_args({"api_key": "sk-123456", "path": "samples/a.txt", "content": "x" * 500})
    assert "sk-123456" not in s and "***" in s, "敏感字段未脱敏"
    assert "…" in s, "超长参数未截断"


def test_sanitize_nested():
    s = audit.sanitize_args({
        "headers": {"Authorization": "Bearer sk-secret-999", "X-Trace": "t1"},
        "items": [{"password": "p@ss", "name": "demo"}],
        "nested": {"deep": {"api_token": "tok-123"}},
    })
    for secret in ("sk-secret-999", "p@ss", "tok-123"):
        assert secret not in s, f"嵌套敏感字段泄露: {secret}"
    assert "demo" in s, "非敏感字段被误删"


def test_connection_closed_and_schema_once(tmp_path, monkeypatch):
    db = tmp_path / "audit.db"
    monkeypatch.setattr(settings, "audit_db_path", str(db))
    audit._initialized_dbs.discard(str(db.resolve()))
    from app.services.detector import detector_scope
    with audit.trace_scope("t-close"):
        with detector_scope():
            for i in range(20):
                guard("call_llm:review")
    assert len(audit.query_trace("t-close")) == 20
    # 连续写入后不应锁库：能正常再次写入并读取
    with audit.trace_scope("t-close"):
        with detector_scope():
            guard("call_llm:review")
    assert len(audit.query_trace("t-close")) == 21
