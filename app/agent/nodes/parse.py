"""parse 节点：文档解析（PDF / Word / 纯文本 → 文本），不依赖 LLM"""
from docx import Document
from pypdf import PdfReader

from app.agent.state import ContractState


def _parse_pdf(path: str) -> str:
    reader = PdfReader(path)
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _parse_docx(path: str) -> str:
    doc = Document(path)
    return "\n".join(p.text for p in doc.paragraphs)


def _parse_text(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def parse_node(state: ContractState) -> dict:
    path = state["file_path"]
    lowered = path.lower()
    if lowered.endswith(".pdf"):
        text = _parse_pdf(path)
    elif lowered.endswith(".docx"):
        text = _parse_docx(path)
    elif lowered.endswith((".txt", ".md")):
        text = _parse_text(path)
    else:
        return {"error": f"不支持的文件格式: {path}"}
    if not text.strip():
        return {"error": "解析结果为空，可能是扫描件或损坏文件"}
    return {"raw_text": text}
