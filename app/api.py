"""ContractGuard HTTP API（FastAPI）

启动：
    uv run uvicorn app.api:app --host 0.0.0.0 --port 8000
接口：
    GET  /healthz              健康检查
    POST /review               上传合同文件（multipart/form-data，字段名 file），同步返回审查结果
    GET  /reviews/{trace_id}   查询某次审查的完整审计 trace 与最终报告

复用现有 runner.run_contract（一次审查 = 一个 trace + 独立检测器实例）与 SQLite 审计库。
"""
import json
import re
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse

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


def _safe_name(name: str) -> str:
    stem = re.sub(r"[^\w\-一-龥]+", "_", Path(name).stem)[:40] or "contract"
    return stem


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.post("/review")
def review(file: UploadFile = File(...)) -> JSONResponse:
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

    result = run_contract(str(out))
    payload = {
        "trace_id": result.get("trace_id", ""),
        "contract_hash": result.get("contract_hash", ""),
        "elapsed_ms": result.get("elapsed_ms", 0),
        "error": result.get("error") or "",
        "contract_type": result.get("contract_type", ""),
        "plan": result.get("plan") or {},
        "risks": result.get("risks") or [],
        "report": result.get("report") or "",
    }
    return JSONResponse(status_code=500 if payload["error"] and not payload["report"] else 200, content=payload)


@app.get("/reviews/{trace_id}")
def get_review(trace_id: str) -> dict:
    events = audit.query_trace(trace_id)
    if not events:
        raise HTTPException(status_code=404, detail=f"未找到 trace: {trace_id}")
    final = next((e for e in reversed(events) if e.get("node_name") == "final"), None)
    report, error, elapsed_ms = "", "", None
    if final and final.get("detail"):
        try:
            detail = json.loads(final["detail"])
            report = detail.get("report", "")
            error = detail.get("error", "")
            elapsed_ms = detail.get("elapsed_ms")
        except (ValueError, TypeError):
            pass
    return {
        "trace_id": trace_id,
        "contract_hash": final.get("contract_hash", "") if final else "",
        "elapsed_ms": elapsed_ms,
        "error": error,
        "report": report,
        "events": events,
    }
