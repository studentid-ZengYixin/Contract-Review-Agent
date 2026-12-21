"""审计日志（SQLite）：每次审查全链路留痕（PRD 4.9 / 6.4）

记录：trace_id / contract_hash / node_name / node_duration_ms / tool_name /
tool_args(脱敏) / detector_decision / detail(报告或错误) / timestamp

trace 上下文用 contextvars 传递：运行时进入 trace_scope(trace_id)，
检测器与节点自动把事件挂到当前 trace 上；不在 trace 内调用则不落库
（单元测试、一次性调用不会污染审计库）。
"""
import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from app.config import settings

_current_trace: ContextVar[str | None] = ContextVar("audit_trace_id", default=None)
_current_node: ContextVar[str | None] = ContextVar("audit_node", default=None)

# 敏感键名 → 脱敏
_SENSITIVE_KEY = re.compile(r"(key|token|secret|password|passwd|pwd)", re.I)
_MAX_ARG_LEN = 300

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    contract_hash TEXT,
    node_name TEXT,
    node_duration_ms REAL,
    tool_name TEXT,
    tool_args TEXT,
    detector_decision TEXT,
    detail TEXT,
    timestamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_trace ON audit_logs(trace_id);
"""


def _db_path() -> Path:
    p = Path(settings.audit_db_path)
    return p if p.is_absolute() else Path.cwd() / p


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def sanitize_args(args: dict | None) -> str:
    """工具参数脱敏后序列化：敏感键打码，超长截断（PRD 10 敏感字段脱敏）"""
    if not args:
        return ""
    masked = {}
    for k, v in args.items():
        if _SENSITIVE_KEY.search(str(k)):
            masked[k] = "***"
        else:
            s = str(v)
            masked[k] = s if len(s) <= _MAX_ARG_LEN else s[:_MAX_ARG_LEN] + "…"
    return json.dumps(masked, ensure_ascii=False)


def contract_hash_of(path: str) -> str:
    """合同文件 sha256（文件不存在时返回空串）"""
    p = Path(path)
    if not p.is_file():
        return ""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def new_trace_id() -> str:
    return uuid.uuid4().hex[:16]


@contextmanager
def trace_scope(trace_id: str | None):
    """进入一次审查的 trace 上下文"""
    token = _current_trace.set(trace_id or new_trace_id())
    try:
        yield _current_trace.get()
    finally:
        _current_trace.reset(token)


@contextmanager
def node_scope(node_name: str):
    """进入一个节点的上下文（用于把工具调用挂到具体节点名下）"""
    token = _current_node.set(node_name)
    try:
        yield node_name
    finally:
        _current_node.reset(token)


def current_trace_id() -> str | None:
    return _current_trace.get()


def _insert(trace_id: str | None, contract_hash: str = "", node_name: str = "",
            node_duration_ms: float | None = None, tool_name: str = "",
            tool_args: str = "", detector_decision: str = "", detail: str = "") -> None:
    tid = trace_id or _current_trace.get()
    if not tid:
        return  # 不在 trace 内，不落库
    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO audit_logs (trace_id, contract_hash, node_name, node_duration_ms, "
                "tool_name, tool_args, detector_decision, detail, timestamp) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, contract_hash, node_name or (_current_node.get() or ""),
                 node_duration_ms, tool_name, tool_args, detector_decision, detail, _now()),
            )
    except sqlite3.Error as e:  # 审计失败不影响主流程
        print(f"[audit] 写入失败: {e}")


def log_start(contract_hash: str) -> None:
    _insert(None, contract_hash=contract_hash, detail="run_start")


def log_node(node_name: str, duration_ms: float) -> None:
    _insert(None, node_name=node_name, node_duration_ms=round(duration_ms, 2))


def log_tool_call(tool_name: str, args: dict | None, allow: bool, reason: str, action: str) -> None:
    decision = f"{action}: {reason}"
    _insert(None, tool_name=tool_name, tool_args=sanitize_args(args),
            detector_decision=decision, detail="allow" if allow else "block")


def log_final(contract_hash: str, report: str, error: str, elapsed_ms: float) -> None:
    detail = json.dumps(
        {"elapsed_ms": round(elapsed_ms, 1), "error": error,
         "report_len": len(report), "report": report},
        ensure_ascii=False,
    )
    _insert(None, contract_hash=contract_hash, node_name="final",
            node_duration_ms=round(elapsed_ms, 2), detector_decision="error" if error else "ok",
            detail=detail)


def query_trace(trace_id: str) -> list[dict]:
    """按 trace_id 查询完整事件序列"""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs WHERE trace_id = ? ORDER BY id", (trace_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def list_traces(limit: int = 20) -> list[dict]:
    """最近的审查记录概览（按时间倒序）"""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT trace_id, MAX(contract_hash) AS contract_hash, MIN(timestamp) AS started_at, "
            "COUNT(*) AS events FROM audit_logs GROUP BY trace_id ORDER BY MIN(id) DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]