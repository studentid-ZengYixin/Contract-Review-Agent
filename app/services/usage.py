"""token 用量与费用统计：一次审查独立累计（ContextVar 隔离，不跨请求串账）

用量来源：LangChain ChatOpenAI 返回的 AIMessage.usage_metadata：
    {"input_tokens": int, "output_tokens": int, "total_tokens": int,
     "input_token_details": {"cache_read": int}}
费用按 app.config.settings 中可配置的单价（元 / 百万 tokens）估算。
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from app.config import settings


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0

    def add(self, prompt_tokens: int, completion_tokens: int, cached_tokens: int = 0) -> None:
        self.calls += 1
        self.prompt_tokens += max(0, int(prompt_tokens or 0))
        self.completion_tokens += max(0, int(completion_tokens or 0))
        self.cached_tokens += max(0, min(int(cached_tokens or 0), int(prompt_tokens or 0)))

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def estimated_cost(self) -> float:
        """估算费用（元）：缓存命中输入按 cache-hit 单价，其余输入按未命中单价，输出按输出单价"""
        miss = max(0, self.prompt_tokens - self.cached_tokens)
        cost = (
            miss * settings.price_input_per_m
            + self.cached_tokens * settings.price_cache_hit_per_m
            + self.completion_tokens * settings.price_output_per_m
        ) / 1_000_000
        return round(cost, 6)

    def summary(self) -> dict:
        return {
            "calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cached_tokens": self.cached_tokens,
            "total_tokens": self.total_tokens,
            "estimated_cost": self.estimated_cost(),
            "currency": "CNY",
        }


_current_usage: ContextVar["Usage | None"] = ContextVar("usage_tracker", default=None)


@contextmanager
def usage_scope(usage: "Usage | None" = None):
    """为当前执行上下文绑定独立 Usage 累计器（run_contract 内使用）"""
    tracker = usage if usage is not None else Usage()
    token = _current_usage.set(tracker)
    try:
        yield tracker
    finally:
        _current_usage.reset(token)


def current_usage() -> "Usage | None":
    return _current_usage.get()


def record_usage(raw_message) -> None:
    """从 LLM 返回的消息对象中提取 usage_metadata 并累计（不在 usage_scope 内则忽略）"""
    tracker = _current_usage.get()
    if tracker is None or raw_message is None:
        return
    meta = getattr(raw_message, "usage_metadata", None)
    if not isinstance(meta, dict) or not meta:
        return
    prompt = meta.get("input_tokens") or 0
    completion = meta.get("output_tokens") or 0
    details = meta.get("input_token_details") or {}
    cached = 0
    if isinstance(details, dict):
        cached = details.get("cache_read") or 0
    tracker.add(prompt, completion, cached)


def usage_summary() -> dict:
    """当前上下文的用量汇总（不在 scope 内返回空汇总）"""
    tracker = _current_usage.get()
    return tracker.summary() if tracker is not None else Usage().summary()
