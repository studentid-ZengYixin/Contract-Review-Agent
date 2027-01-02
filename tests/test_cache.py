"""同合同结果缓存测试（Fake，零费用）：默认关闭、命中复用、引擎/规则库隔离、失败不缓存"""
from app.config import settings
from app.services import audit, cache, runner


def _setup(tmp_path, monkeypatch, enabled=True):
    db = tmp_path / "audit.db"
    monkeypatch.setattr(settings, "audit_db_path", str(db))
    audit._initialized_dbs.discard(str(db.resolve()))
    cdb = tmp_path / "cache.db"
    monkeypatch.setattr(settings, "cache_db_path", str(cdb))
    cache._initialized.discard(str(cdb.resolve()))
    monkeypatch.setattr(settings, "cache_enabled", enabled)
    return cdb


def test_cache_disabled_by_default(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, enabled=False)
    cache.put_cached("h1", "agent", {"report": "x"})
    assert cache.get_cached("h1", "agent") is None


def test_cache_put_get_and_isolation(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    cache.put_cached("h1", "agent", {"report": "x", "error": ""})
    assert cache.get_cached("h1", "agent")["report"] == "x"
    assert cache.get_cached("h1", "workflow") is None
    assert cache.get_cached("h2", "agent") is None


def test_cache_skips_error_results(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    cache.put_cached("h1", "agent", {"error": "boom"})
    assert cache.get_cached("h1", "agent") is None


def test_cache_key_changes_with_rules_fingerprint(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    k1 = cache.cache_key("h1", "agent")
    monkeypatch.setattr(cache, "rules_fingerprint", lambda: "changed")
    assert cache.cache_key("h1", "agent") != k1


def test_runner_reuses_cached_result(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    p = tmp_path / "合同.txt"
    p.write_text("劳动合同\n第一条 期限\n本合同期限为一年。\n", encoding="utf-8")
    calls = {"n": 0}

    def fake_agent(file_path, fallback=None):
        calls["n"] += 1
        return {"report": "报告", "contract_type": "劳动合同", "risks": [], "engine": "agent",
                "steps": 1, "tool_calls": 0}

    monkeypatch.setattr(runner, "run_agent_loop", fake_agent)
    r1 = runner.run_contract(str(p), engine="agent")
    r2 = runner.run_contract(str(p), engine="agent")
    assert calls["n"] == 1
    assert not r1.get("cached") and r2.get("cached") is True
    assert r2["trace_id"] == r1["trace_id"]
    assert r2["report"] == "报告"
