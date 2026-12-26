"""split 节点：条款切分

- 超长合同按字符预算分块切分（最多 MAX_SPLIT_CHUNKS 块，兼容检测器连续调用上限 5），再合并条款，
  避免整篇合同一次性送入撑爆上下文。
"""
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agent.state import ContractState
from app.llm import invoke_with_retry
from app.services.detector import guard

SPLIT_CHUNK_CHARS = 12000  # 单块条款文本上限（字符数）
MAX_SPLIT_CHUNKS = 4       # 最多分块数（与检测器连续调用上限 5 兼容）


def split_text_chunks(text: str, max_chars: int = SPLIT_CHUNK_CHARS,
                      max_chunks: int = MAX_SPLIT_CHUNKS) -> list[str]:
    """按行把合同文本分块：不拆行（单行超长时硬切），块数超过 max_chunks 时其余并入最后一块"""
    text = text or ""
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for line in text.splitlines(keepends=True):
        if len(line) > max_chars:  # 超长单行硬切
            if cur:
                chunks.append("".join(cur))
                cur, cur_len = [], 0
            for i in range(0, len(line), max_chars):
                chunks.append(line[i:i + max_chars])
            continue
        if cur and cur_len + len(line) > max_chars:
            chunks.append("".join(cur))
            cur, cur_len = [], 0
        cur.append(line)
        cur_len += len(line)
    if cur:
        chunks.append("".join(cur))
    if len(chunks) > max_chunks:
        chunks = chunks[: max_chunks - 1] + ["".join(chunks[max_chunks - 1:])]
    return chunks


class Clause(BaseModel):
    no: str = Field(description="条款序号，如'第一条'")
    title: str = Field(description="条款标题，如'违约责任'")
    content: str = Field(description="该条款的完整内容")


class SplitResult(BaseModel):
    clauses: list[Clause] = Field(description="切分后的条款列表")


SPLIT_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "你是合同条款切分专家。将合同全文切分为独立条款，保留每条的顺序号、标题和完整内容。不要遗漏任何条款，也不要合并不同条款。{rework_hint}"),
    ("human", "{text}"),
])


def split_node(state: ContractState, chain) -> dict:
    if state.get("error"):
        return {}
    rework_reason = state.get("rework_reason")
    hint = f"（上一轮切分质量不足，原因：{rework_reason}，请重新切分并改进切分质量）" if rework_reason else ""
    chunks = split_text_chunks(state["raw_text"])
    clauses: list[dict] = []
    for chunk in chunks:
        allow, d = guard("call_llm:split")
        if not allow:
            return {"error": f"检测器拦截：{d.reason}"}
        result, err = invoke_with_retry(chain, {"text": chunk, "rework_hint": hint})
        if err:
            return {"error": f"条款切分失败（{type(err).__name__}）：{err}"}
        clauses.extend(c.model_dump() for c in result.clauses)
    return {"clauses": clauses}
