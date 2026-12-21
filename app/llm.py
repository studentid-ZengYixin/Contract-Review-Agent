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
