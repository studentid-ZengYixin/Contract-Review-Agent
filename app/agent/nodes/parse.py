"""parse 节点：文档解析（PDF / Word / 纯文本 → 文本），不依赖 LLM"""
from docx import Document
from pypdf import PdfReader

from app.agent.state import ContractState
from app.services import audit
from app.services.detector import guard
from app.services.guard_text import sanitize_contract_text


def _parse_pdf(path: str) -> str:
    reader = PdfReader(path)
    text = "\n".join((page.extract_text() or "").strip() for page in reader.pages)
    # 全文提取为空时，逐页重试并只保留非空页（换提取方式）
    if not text.strip():
        text = "\n".join(
            (page.extract_text() or "").strip()
            for page in reader.pages
            if (page.extract_text() or "").strip()
        )
    return text


def _parse_docx(path: str) -> str:
    doc = Document(path)
    text = "\n".join(p.text for p in doc.paragraphs)
    # 段落为空时，改用表格提取（合同条款可能放在表格里）
    if not text.strip():
        rows = []
        for table in doc.tables:
            for row in table.rows:
                rows.append(" ".join(cell.text for cell in row.cells))
        text = "\n".join(rows)
    return text


def _parse_text(path: str) -> str:
    # 依次尝试常见编码（utf-8 → gbk），避免中文文件报编码错误
    last_error = None
    for enc in ("utf-8", "gbk"):
        try:
            with open(path, encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError as e:
            last_error = e
    raise last_error


def parse_node(state: ContractState) -> dict:
    path = state["file_path"]
    allow, d = guard("read_file", {"path": path})
    if not allow:
        return {"error": f"检测器拦截：{d.reason}"}
    lowered = path.lower()
    if lowered.endswith(".pdf"):
        parser = _parse_pdf
    elif lowered.endswith(".docx"):
        parser = _parse_docx
    elif lowered.endswith((".txt", ".md")):
        parser = _parse_text
    else:
        return {"error": f"不支持的文件格式: {path}"}

    try:
        text = parser(path)
    except Exception as e:
        # 解析失败统一走 error 字段，不抛裸异常（TECH §6.3）
        return {"error": f"解析失败（{type(e).__name__}）：{e}"}

    if not text.strip():
        return {"error": "解析结果为空，可能是扫描件或损坏文件"}
    # 文本层防护：命中注入模式才替换（正常合同原样返回，不影响评测口径），并写审计
    cleaned, hits = sanitize_contract_text(text)
    if hits:
        audit.log_security_event("input_guard", {"action": "sanitize", "hits": hits})
    return {"raw_text": cleaned}
