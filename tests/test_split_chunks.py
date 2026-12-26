"""split 节点分块逻辑单元测试（pytest，不调 LLM）"""
from types import SimpleNamespace

from app.agent.nodes.split import MAX_SPLIT_CHUNKS, Clause, split_node, split_text_chunks


def test_short_text_single_chunk():
    text = "第一条 合同期限\n第二条 工资"
    assert split_text_chunks(text, max_chars=100) == [text]


def test_split_respects_char_budget_at_line_boundaries():
    text = "\n".join(f"line-{i:02d}-" + "x" * 30 for i in range(10)) + "\n"
    chunks = split_text_chunks(text, max_chars=120, max_chunks=10)
    assert len(chunks) > 1
    assert "".join(chunks) == text
    assert all(len(c) <= 120 for c in chunks)


def test_oversized_line_hard_sliced():
    text = "a" * 250
    chunks = split_text_chunks(text, max_chars=100, max_chunks=10)
    assert [len(c) for c in chunks] == [100, 100, 50]


def test_chunk_count_capped_and_tail_merged():
    text = "\n".join(["x" * 50] * 20)
    chunks = split_text_chunks(text, max_chars=50, max_chunks=MAX_SPLIT_CHUNKS)
    assert len(chunks) == MAX_SPLIT_CHUNKS
    assert "".join(chunks) == text


class _FakeChain:
    def __init__(self):
        self.calls = []

    def invoke(self, inputs):
        self.calls.append(inputs)
        return SimpleNamespace(clauses=[Clause(no="第一条", title="标题", content=inputs["text"][:8])])


def test_split_node_batches_long_contract():
    long_text = "\n".join(["x" * 60] * 300)  # 约 18000 字符 → 超过 12000 上限，切 2 块
    chain = _FakeChain()
    result = split_node({"file_path": "x", "raw_text": long_text}, chain)
    assert len(chain.calls) == 2
    assert len(result["clauses"]) == 2
    assert all("error" not in result for _ in [0])
