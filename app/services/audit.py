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
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from app.config import settings

_current_trace: ContextVar[str | None] = ContextVar("audit_trace_id", default=None)
_current_node: ContextVar[str | None] = ContextVar("audit_node", default=None)

# 敏感键名 → 脱敏
_SENSITIVE_KEY = re.compile(r"(key|token|secret|password|passwd|pwd|authorization|cookie|credential)", re.I)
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


_init_lock = threading.Lock()
_initialized_dbs: set[str] = set()


@contextmanager
def _connect():
    """打开连接：按库文件路径只初始化一次表结构（WAL），用完显式关闭。

    注意：sqlite3 的 `with conn:` 只负责 commit/rollback，不会 close，
    所以这里自己管理 commit + close，避免每次写入泄漏连接 / 锁库。
    """
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    try:
        conn.row_factory = sqlite3.Row
        key = str(path.resolve())
        if key not in _initialized_dbs:
            with _init_lock:
                if key not in _initialized_dbs:
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.executescript(_SCHEMA)
                    _initialized_dbs.add(key)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _truncate(s: str, limit: int = _MAX_ARG_LEN) -> str:
    return s if len(s) <= limit else s[:limit] + "…"


def _sanitize(value, depth: int = 0):
    """递归脱敏：任意层级的敏感键打码，超长字符串截断，限制嵌套深度"""
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        return {
            str(k): "***" if _SENSITIVE_KEY.search(str(k)) else _sanitize(v, depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize(v, depth + 1) for v in value[:20]]
    return _truncate(str(value))


def sanitize_args(args: dict | None) -> str:
    """工具参数脱敏后序列化：敏感键打码（含嵌套），超长截断（PRD 10 敏感字段脱敏）"""
    if not args:
        return ""
    s = json.dumps(_sanitize(args), ensure_ascii=False)
    return _truncate(s, _MAX_ARG_LEN * 4)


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


def log_security_event(node_name: str, detail: dict) -> None:
    """文本层安全事件（输入注入检测 / 输出校验告警），仅在 trace 上下文内落库"""
    _insert(None, node_name=node_name, detector_decision="security",
            detail=_truncate(json.dumps(detail, ensure_ascii=False), 1000))


def log_agent_step(step: int, content: str, tool_calls: list[dict] | None, duration_ms: float) -> None:
    """Agent 主循环的一步：记录模型本轮输出（截断）与它自选的工具调用（参数脱敏）"""
    calls = []
    for c in tool_calls or []:
        if isinstance(c, dict):
            calls.append({"name": str(c.get("name", "")), "args": _sanitize(c.get("args") or {})})
    detail = json.dumps(
        {"content": _truncate(str(content or ""), 200), "tool_calls": calls},
        ensure_ascii=False,
    )
    _insert(None, node_name=f"agent_step_{step}", node_duration_ms=round(duration_ms, 2),
            detail=_truncate(detail, 2000))


def log_final(contract_hash: str, report: str, error: str, elapsed_ms: float,
              usage: dict | None = None, extra: dict | None = None) -> None:
    payload = {
        "elapsed_ms": round(elapsed_ms, 1), "error": error,
        "report_len": len(report), "report": report, "usage": usage or {},
    }
    if extra:
        payload.update(extra)  # 例如 engine / steps / tool_calls / fallback_reason（向后兼容：旧调用不传）
    detail = json.dumps(payload, ensure_ascii=False)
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
