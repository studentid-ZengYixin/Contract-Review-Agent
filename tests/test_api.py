"""HTTP API 单元测试（pytest，不调 LLM；monkeypatch 掉 run_contract）"""
import io

from fastapi.testclient import TestClient

from app import api
from app.config import settings
from app.services import audit


def _fake_run_contract(path: str) -> dict:
    tid = audit.new_trace_id()
    with audit.trace_scope(tid):
        audit.log_start("hash-abc")
        audit.log_node("parse", 3.2)
        audit.log_final("hash-abc", "# 报告\n内容", "", 123.4)
    return {
        "trace_id": tid, "contract_hash": "hash-abc", "elapsed_ms": 123.4,
        "error": "", "contract_type": "劳动合同", "plan": {"selected_rule_ids": ["R001"]},
        "risks": [{"clause_ref": "第三条", "risk_type": "违约金过高", "level": "high"}],
        "report": "# 报告\n内容",
    }


def test_api_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audit_db_path", str(tmp_path / "audit.db"))
    audit._initialized_dbs.discard(str((tmp_path / "audit.db").resolve()))
    monkeypatch.setattr(api, "run_contract", _fake_run_contract)
    monkeypatch.setattr(api, "UPLOAD_DIR", tmp_path / "uploads")
    client = TestClient(api.app)

    assert client.get("/healthz").json() == {"status": "ok"}

    resp = client.post("/review", files={"file": ("合同.txt", io.BytesIO("劳动合同正文".encode()), "text/plain")})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["trace_id"] and body["contract_type"] == "劳动合同"
    assert body["risks"] and "报告" in body["report"]

    detail = client.get(f"/reviews/{body['trace_id']}")
    assert detail.status_code == 200
    d = detail.json()
    assert "报告" in d["report"] and d["elapsed_ms"] == 123.4
    assert any(e["node_name"] == "final" for e in d["events"])


def test_api_rejects_bad_input(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "UPLOAD_DIR", tmp_path / "uploads")
    client = TestClient(api.app)
    r1 = client.post("/review", files={"file": ("virus.exe", io.BytesIO(b"x"), "application/octet-stream")})
    assert r1.status_code == 400
    r2 = client.post("/review", files={"file": ("empty.txt", io.BytesIO(b""), "text/plain")})
    assert r2.status_code == 400
    assert client.get("/reviews/not-exist").status_code == 404


def test_api_auth_and_rate_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audit_db_path", str(tmp_path / "audit.db"))
    audit._initialized_dbs.discard(str((tmp_path / "audit.db").resolve()))
    monkeypatch.setattr(settings, "api_key", "secret-key")
    monkeypatch.setattr(settings, "rate_limit_per_minute", 2)
    monkeypatch.setattr(api, "run_contract", _fake_run_contract)
    monkeypatch.setattr(api, "UPLOAD_DIR", tmp_path / "uploads")
    api._rate_hits.clear()

    def _files():
        return {"file": ("合同.txt", io.BytesIO("劳动合同正文".encode()), "text/plain")}

    client = TestClient(api.app)
    try:
        assert client.get("/healthz").status_code == 200  # 健康检查不鉴权

        assert client.post("/review", files=_files()).status_code == 401  # 缺少 X-API-Key
        headers = {"X-API-Key": "secret-key"}
        assert client.post("/review", files=_files(), headers=headers).status_code == 200
        assert client.post("/review", files=_files(), headers=headers).status_code == 200
        r3 = client.post("/review", files=_files(), headers=headers)
        assert r3.status_code == 429  # 超过每分钟 2 次
        assert "Retry-After" in r3.headers
    finally:
        api._rate_hits.clear()
