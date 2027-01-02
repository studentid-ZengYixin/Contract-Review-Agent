"""同合同结果缓存（默认关闭）：同合同 + 引擎 + 规则库指纹 → 复用上次成功结果

- 默认关闭（CACHE_ENABLED=false）：避免影响测试与评测口径；开启后重复审查同一合同不再烧 token
- 缓存 key = contract_hash + engine + 规则库内容指纹（规则库一改自动失效）
- 只缓存成功结果（无 error）；命中时返回上次结果并标 cached=True（保留原 trace_id）
"""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from app.config import settings
from app.services.rules import RULES_PATH

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS result_cache ("
    "cache_key TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL)"
)
_initialized: set[str] = set()


@contextmanager
def _connect():
    path = Path(settings.cache_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10)
    try:
        key = str(path.resolve())
        if key not in _initialized:
            conn.execute(_SCHEMA)
            conn.commit()
            _initialized.add(key)
        yield conn
    finally:
        conn.close()


def rules_fingerprint() -> str:
    """规则库内容指纹：规则改了缓存自动失效"""
    return hashlib.sha256(RULES_PATH.read_bytes()).hexdigest()[:12]


def cache_key(contract_hash: str, engine: str) -> str:
    raw = f"{contract_hash}|{engine}|{rules_fingerprint()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def get_cached(contract_hash: str, engine: str) -> dict | None:
    if not settings.cache_enabled:
        return None
    with _connect() as conn:
        row = conn.execute(
            "SELECT result FROM result_cache WHERE cache_key = ?", (cache_key(contract_hash, engine),)
        ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except (ValueError, TypeError):
        return None


def put_cached(contract_hash: str, engine: str, result: dict) -> None:
    if not settings.cache_enabled or result.get("error"):
        return
    payload = {k: v for k, v in result.items() if k != "cached"}
    try:
        text = json.dumps(payload, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO result_cache (cache_key, result, created_at) VALUES (?, ?, datetime('now'))",
            (cache_key(contract_hash, engine), text),
        )
        conn.commit()
