"""LLM 封装：DeepSeek 走 OpenAI 兼容接口"""
from langchain_openai import ChatOpenAI

from app.config import settings


def get_llm() -> ChatOpenAI:
    """返回统一的 ChatOpenAI 实例（指向 DeepSeek）"""
    return ChatOpenAI(
        model=settings.deepseek_model,
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
        temperature=settings.deepseek_temperature,
        timeout=settings.deepseek_timeout,
        max_retries=2,
    )


def invoke_with_retry(chain, inputs: dict, retries: int = 1):
    """调用结构化输出链，失败自动重试；返回 (result, error)。

    用于缓解 DeepSeek 结构化输出偶发的 JSON 解析失败（ValidationError），
    重试后仍失败则返回 (None, last_error)，由调用方写入 state.error。
    """
    last_err = None
    for _ in range(retries + 1):
        try:
            return chain.invoke(inputs), None
        except Exception as e:
            last_err = e
    return None, last_err
