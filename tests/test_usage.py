"""token 用量与费用统计单元测试（pytest，不调 LLM）"""
from types import SimpleNamespace

from app.config import settings
from app.services.usage import record_usage, usage_scope, usage_summary


def test_usage_scope_and_cost(monkeypatch):
    monkeypatch.setattr(settings, "price_input_per_m", 2.0)
    monkeypatch.setattr(settings, "price_cache_hit_per_m", 0.04)
    monkeypatch.setattr(settings, "price_output_per_m", 8.0)
    fake = SimpleNamespace(usage_metadata={
        "input_tokens": 1_000_000,
        "output_tokens": 500_000,
        "total_tokens": 1_500_000,
        "input_token_details": {"cache_read": 200_000},
    })
    with usage_scope():
        record_usage(fake)
        s = usage_summary()
    assert s["calls"] == 1
    assert s["prompt_tokens"] == 1_000_000
    assert s["completion_tokens"] == 500_000
    assert s["cached_tokens"] == 200_000
    assert s["total_tokens"] == 1_500_000
    # 800k × 2 + 200k × 0.04 + 500k × 8 = 5,608,000 / 1e6 = 5.608 元
    assert abs(s["estimated_cost"] - 5.608) < 1e-6


def test_record_usage_outside_scope_ignored():
    fake = SimpleNamespace(usage_metadata={"input_tokens": 10, "output_tokens": 5})
    record_usage(fake)  # 不在 usage_scope 内：不报错、不累计
    s = usage_summary()
    assert s["calls"] == 0 and s["total_tokens"] == 0


def test_usage_nested_scopes_isolated():
    with usage_scope() as outer:
        outer.add(100, 10)
        with usage_scope() as inner:
            inner.add(1, 1)
            assert usage_summary()["calls"] == 1
        assert usage_summary()["total_tokens"] == 110
    assert usage_summary()["calls"] == 0


def test_record_usage_tolerates_missing_metadata():
    with usage_scope():
        record_usage(SimpleNamespace())
        record_usage(None)
        assert usage_summary()["calls"] == 0


def test_structured_chain_records_usage(monkeypatch):
    from langchain_core.prompts import ChatPromptTemplate
    from langchain_core.runnables import RunnableLambda
    from pydantic import BaseModel

    from app import llm as llm_mod

    class Schema(BaseModel):
        ok: bool

    class FakeLLM:
        def with_structured_output(self, schema, include_raw=True):
            msg = SimpleNamespace(usage_metadata={"input_tokens": 100, "output_tokens": 20}, content='{"ok": true}')
            return RunnableLambda(lambda _inputs: {"raw": msg, "parsed": Schema(ok=True)})

    monkeypatch.setattr(llm_mod, "get_llm", lambda: FakeLLM())
    prompt = ChatPromptTemplate.from_messages([("human", "{q}")])
    chain = llm_mod.structured_chain(prompt, Schema)
    with usage_scope():
        out = chain.invoke({"q": "hi"})
        s = usage_summary()
    assert out.ok is True
    assert s["calls"] == 1 and s["prompt_tokens"] == 100 and s["completion_tokens"] == 20
