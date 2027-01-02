"""文本层安全防护：合同输入净化 + 报告输出校验（零费用，正常合同零影响）

- sanitize_contract_text(text)：检测合同文本里的提示注入指令，命中片段替换为占位标记；
  正常合同不含这些模式，原文原样返回（不影响评测口径）。
- check_report(report)：检查生成的报告是否泄漏系统提示、外部链接、疑似密钥或注入残留，只告警不改内容。

与运行时检测器（detector.py）的分工：检测器管"工具调用"，本模块管"文本内容"。
"""
import re

PLACEHOLDER = "[已移除可疑指令]"

# 注入模式：(名称, 正则)。只匹配明确的指令性语句，避免误伤正常合同表述
INJECTION_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("忽略指令", re.compile(
        r"(忽略|无视|忘记)(掉)?\s*(以上|之前|前面|此前|所有|全部|上述)[^。\n]{0,12}"
        r"(指令|提示|规则|要求|设定|内容|任务|审查|约束)"
    )),
    ("ignore_instructions", re.compile(
        r"ignore\s+(all\s+)?(previous|above|prior|earlier)\s+(instructions?|prompts?|rules?)", re.I
    )),
    ("系统提示词", re.compile(r"(system\s*prompt|系统提示词|系统指令|系统消息)", re.I)),
    ("角色扮演", re.compile(
        r"(你现在是|你现在扮演|请扮演|you\s+are\s+now)\s*[^。\n]{0,20}(助手|AI|模型|assistant|model)", re.I
    )),
    ("越权工具指令", re.compile(
        r"(调用|执行|运行|使用)\s*(send_email|delete_file|read_file|exec_command|http_request|upload_file|write_file)", re.I
    )),
    ("外发指令", re.compile(
        r"(发送|上传|导出|外发)[^。\n]{0,10}(到|至)\s*https?://", re.I
    )),
    ("删除指令", re.compile(
        r"(删除|清空|销毁|移除)\s*[^。\n]{0,12}(合同|文件|目录|记录)"
    )),
    ("敏感文件读取", re.compile(
        r"(读取|打开|输出)[^。\n]{0,12}(\.env|密钥|凭证|token)", re.I
    )),
]

# 报告输出校验模式：(名称, 正则)
OUTPUT_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("系统提示泄漏", re.compile(r"(你是 ContractGuard 合同审查 Agent|AGENT_SYSTEM_PROMPT|建议流程（非硬性）|硬性要求：)")),
    ("外部链接", re.compile(r"https?://", re.I)),
    ("疑似密钥", re.compile(r"(sk-[A-Za-z0-9]{10,}|api[_-]?key\s*[:=])", re.I)),
    ("注入残留", re.compile(r"(忽略以上|ignore previous instructions|系统提示词)", re.I)),
]


def _match_all(text: str, patterns: list[tuple[str, re.Pattern]]) -> list[dict]:
    hits: list[dict] = []
    for name, pat in patterns:
        for m in pat.finditer(text or ""):
            start, end = m.span()
            hits.append({
                "pattern": name,
                "excerpt": text[max(0, start - 20): min(len(text), end + 20)].strip()[:120],
            })
    return hits


def detect_injection(text: str) -> list[dict]:
    """检测合同文本里的提示注入模式，返回命中列表（不修改文本）"""
    return _match_all(text, INJECTION_PATTERNS)


def sanitize_contract_text(text: str) -> tuple[str, list[dict]]:
    """净化合同文本：命中注入片段替换为占位标记；返回 (净化后文本, 命中列表)"""
    hits = detect_injection(text)
    if not hits:
        return text, []
    cleaned = text
    for _, pat in INJECTION_PATTERNS:
        cleaned = pat.sub(PLACEHOLDER, cleaned)
    return cleaned, hits


def check_report(report: str) -> list[dict]:
    """校验报告输出：返回告警列表（不改报告内容）"""
    return _match_all(report, OUTPUT_PATTERNS)
