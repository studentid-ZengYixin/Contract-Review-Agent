"""ContractGuard HTTP API（FastAPI）

启动：
    uv run uvicorn app.api:app --host 0.0.0.0 --port 8000
接口：
    GET  /healthz              健康检查
    POST /review               上传合同文件（multipart/form-data，字段名 file），同步返回审查结果
    GET  /reviews/{trace_id}   查询某次审查的完整审计 trace 与最终报告

可选防护（见 app/config.py）：
    API_KEY 非空 → /review 与 /reviews/{trace_id} 要求请求头 X-API-Key 匹配
    RATE_LIMIT_PER_MINUTE > 0 → 按客户端 IP 做 60 秒滑动窗口限流（超限 429）

复用现有 runner.run_contract（一次审查 = 一个 trace + 独立检测器实例）与 SQLite 审计库。
"""
import json
import re
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from app.config import settings
from app.services import audit
from app.services.runner import run_contract

ROOT = Path(__file__).resolve().parents[1]
UPLOAD_DIR = ROOT / "uploads"
ALLOWED_SUFFIXES = {".txt", ".md", ".pdf", ".docx"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB

app = FastAPI(
    title="ContractGuard API",
    description="合同审查 Agent HTTP 接口（审查 + 审计 trace 查询）",
    version="0.1.0",
)

# 限流状态：按客户端 IP 记录最近 60 秒内的请求时间戳
_rate_hits: dict[str, deque] = {}
_rate_lock = threading.Lock()


def _verify_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """可选鉴权：配置了 API_KEY 时，要求请求头 X-API-Key 匹配"""
    if settings.api_key and x_api_key != settings.api_key:
        raise HTTPException(status_code=401, detail="未授权：缺少或错误的 X-API-Key",
                            headers={"WWW-Authenticate": "ApiKey"})


def _check_rate_limit(request: Request) -> None:
    """可选限流：RATE_LIMIT_PER_MINUTE > 0 时，按客户端 IP 做 60 秒滑动窗口计数"""
    limit = settings.rate_limit_per_minute
    if limit <= 0:
        return
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _rate_lock:
        dq = _rate_hits.setdefault(ip, deque())
        while dq and now - dq[0] > 60:
            dq.popleft()
        if len(dq) >= limit:
            retry_after = max(1, int(60 - (now - dq[0])) + 1)
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试",
                                headers={"Retry-After": str(retry_after)})
        dq.append(now)


def _safe_name(name: str) -> str:
    stem = re.sub(r"[^\w\-一-龥]+", "_", Path(name).stem)[:40] or "contract"
    return stem


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.post("/review", dependencies=[Depends(_verify_api_key), Depends(_check_rate_limit)])
def review(file: UploadFile = File(...), engine: str | None = None) -> JSONResponse:
    if engine is not None and engine not in ("workflow", "agent"):
        raise HTTPException(status_code=400, detail=f"未知引擎：{engine}（可选：workflow / agent）")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(status_code=400, detail=f"不支持的文件格式: {suffix or '未知'}（支持 txt/md/pdf/docx）")
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 10MB 限制")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    out = UPLOAD_DIR / f"{ts}_{_safe_name(file.filename or 'contract')}{suffix}"
    out.write_bytes(data)

    # 不传 engine 时保持旧调用方式（兼容只接受一个位置参数的 monkeypatch / 旧客户端）
    result = run_contract(str(out)) if engine is None else run_contract(str(out), engine=engine)
    payload = {
        "trace_id": result.get("trace_id", ""),
        "contract_hash": result.get("contract_hash", ""),
        "elapsed_ms": result.get("elapsed_ms", 0),
        "error": result.get("error") or "",
        "contract_type": result.get("contract_type", ""),
        "plan": result.get("plan") or {},
        "risks": result.get("risks") or [],
        "report": result.get("report") or "",
        "usage": result.get("usage") or {},
        "engine": result.get("engine", "workflow"),
        "steps": result.get("steps", 0),
        "tool_calls": result.get("tool_calls", 0),
        "fallback_reason": result.get("fallback_reason", ""),
    }
    return JSONResponse(status_code=500 if payload["error"] and not payload["report"] else 200, content=payload)


@app.get("/reviews/{trace_id}", dependencies=[Depends(_verify_api_key), Depends(_check_rate_limit)])
def get_review(trace_id: str) -> dict:
    events = audit.query_trace(trace_id)
    if not events:
        raise HTTPException(status_code=404, detail=f"未找到 trace: {trace_id}")
    final = next((e for e in reversed(events) if e.get("node_name") == "final"), None)
    report, error, elapsed_ms, usage = "", "", None, {}
    detail = {}
    if final and final.get("detail"):
        try:
            detail = json.loads(final["detail"])
            report = detail.get("report", "")
            error = detail.get("error", "")
            elapsed_ms = detail.get("elapsed_ms")
            usage = detail.get("usage") or {}
        except (ValueError, TypeError):
            detail = {}
    return {
        "trace_id": trace_id,
        "contract_hash": final.get("contract_hash", "") if final else "",
        "elapsed_ms": elapsed_ms,
        "error": error,
        "report": report,
        "usage": usage,
        "engine": detail.get("engine", ""),
        "steps": detail.get("steps"),
        "tool_calls": detail.get("tool_calls"),
        "events": events,
    }
