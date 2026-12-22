"""LLM 结构化输出兜底解析测试（pytest，不依赖真实 LLM）"""
from pydantic import BaseModel

from app.llm import parse_structured_text, strip_code_fence


class _Demo(BaseModel):
    name: str
    score: float


def test_strip_code_fence_json():
    raw = '```json\n{"name": "劳动合同", "score": 0.9}\n```'
    m = parse_structured_text(_Demo, raw)
    assert m.name == "劳动合同" and m.score == 0.9


def test_parse_plain_json():
    m = parse_structured_text(_Demo, '{"name": "租赁", "score": 1}')
    assert m.name == "租赁"


def test_strip_code_fence_bare():
    assert strip_code_fence("```\nabc\n```") == "abc"
    assert strip_code_fence("  abc  ") == "abc"
