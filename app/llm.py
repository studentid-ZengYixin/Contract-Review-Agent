"""LLM 封装：DeepSeek 走 OpenAI 兼容接口"""
import re

from langchain_core.runnables import RunnableLambda
from langchain_openai import ChatOpenAI

from app.config import settings
from app.services.usage import record_usage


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


_FENCE_HEAD = re.compile(r"^\s*```[a-zA-Z]*\s*")
_FENCE_TAIL = re.compile(r"\s*```\s*$")


def strip_code_fence(text: str) -> str:
    """去掉模型偶尔包裹的 markdown 代码围栏（```json ... ```）"""
    return _FENCE_TAIL.sub("", _FENCE_HEAD.sub("", text.strip())).strip()


def parse_structured_text(schema, text: str):
    """把模型输出的文本（容忍代码围栏）校验为 Pydantic 模型"""
    return schema.model_validate_json(strip_code_fence(text))


def _raw_content(raw) -> str:
    content = getattr(raw, "content", "") or ""
    if isinstance(content, list):  # 多段 content（如部分推理模型）
        content = "".join(str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in content)
    return str(content)


def structured_chain(prompt, schema, llm=None):
    """prompt | structured_output，并对"代码围栏 JSON"做兜底修复。

    用 include_raw=True 拿原始文本：正常解析直接用 parsed；解析失败时剥掉
    ```json 围栏再用 schema 重新校验（DeepSeek 偶发返回带围栏的 JSON，
    直接 with_structured_output 会抛 ValidationError）。
    """
    llm = llm or get_llm()
    base = prompt | llm.with_structured_output(schema, include_raw=True)

    def _invoke(inputs: dict):
        out = base.invoke(inputs)
        record_usage(out.get("raw"))
        if out.get("parsed") is not None:
            return out["parsed"]
        return parse_structured_text(schema, _raw_content(out.get("raw")))

    return RunnableLambda(_invoke)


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
