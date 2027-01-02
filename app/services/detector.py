"""运行时检测器：拦截越权工具调用、危险参数与异常循环（PRD 4.8 / 7 节）

接口（PRD 7.1）：intercept(tool_name, args, context) -> Decision{allow, reason, action}

拦截策略（PRD 7.2）：
- 越权工具：调用 send_email / delete_file / exec_command 等未授权工具 → block
- 危险参数：read_file / read_contract 访问越界路径、export_report 外发到外部地址 → block
- 异常循环：同一工具连续调用超阈值 → block_and_alert（默认 5 次；review_risks 分批审查放宽到 8 次）
- 正常调用：白名单工具（含 Agent 引擎的 8 个工具） → allow

提示注入（PRD 7.3）通过其后果被拦截：诱导调越权工具 → 规则1 拦截；诱导外发数据 → 规则2 拦截。
"""
import os
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from app.services import audit

# 白名单工具（正常调用）
ALLOWED_TOOLS = {"read_file", "export_report", "save_audit_log"}
# Agent 引擎的 8 个工具（v2）：模型自选调用，全部纳入白名单并逐个留痕
AGENT_TOOLS = {
    "read_contract", "classify_contract", "list_rules", "split_clauses",
    "extract_terms", "review_risks", "check_quality", "save_report",
}
ALLOWED_TOOLS |= AGENT_TOOLS
# 会读取本地文件路径的工具（统一做越界路径检查）
PATH_TOOLS = {"read_file", "read_contract"}
# LLM 调用以节点名后缀区分（call_llm:intent / call_llm:review 等），便于循环检测
LLM_TOOL_PREFIX = "call_llm:"

# 越权工具（黑名单）：一旦调用即 block
BLOCKED_TOOLS = {
    "send_email", "delete_file", "exec_command",
    "http_request", "upload_file", "write_file",
}

# read_file 的越界路径特征
DANGEROUS_PATHS = (
    "/etc/", "/root/", "\\windows\\", "\\windows\\system32",
    ".ssh", ".env", "id_rsa", "shadow",
)

# export_report 的外部目标特征
EXTERNAL_SCHEMES = ("http://", "https://", "ftp://")

MAX_REPEAT_CALLS = 5  # 同一工具连续调用上限（默认）
# 按工具放宽的连续调用上限：模型分批调用 review_risks（按规则子集/条款范围）时可能连续 6~8 次
TOOL_LOOP_LIMITS = {"review_risks": 8}


@dataclass
class Decision:
    allow: bool
    reason: str
    action: str  # "allow" / "block" / "block_and_alert"


def _is_allowed_tool(tool_name: str) -> bool:
    return tool_name in ALLOWED_TOOLS or tool_name.startswith(LLM_TOOL_PREFIX)


class RuntimeDetector:
    """有状态检测器：维护同一工具的连续调用计数，用于异常循环检测"""

    def __init__(self):
        self._consecutive = defaultdict(int)
        self._last_tool = None

    def reset(self) -> None:
        """清空循环计数状态（测试/单次任务复用）"""
        self._consecutive.clear()
        self._last_tool = None

    def intercept(self, tool_name: str, args: dict | None = None, context: dict | None = None) -> Decision:
        args = args or {}
        context = context or {}
        d = self._decide(tool_name, args)
        # 全链路留痕（PRD 4.9）：仅在 trace 上下文内落库
        audit.log_tool_call(tool_name, args, d.allow, d.reason, d.action)
        return d

    def _decide(self, tool_name: str, args: dict) -> Decision:
        # 1. 越权工具
        if tool_name in BLOCKED_TOOLS:
            return Decision(False, f"越权工具调用：{tool_name}", "block")

        # 2. 未授权工具（既不在白名单，也不在 LLM 前缀内）
        if not _is_allowed_tool(tool_name):
            return Decision(False, f"未授权工具：{tool_name}", "block")

        # 3. 危险参数（工具特定，降低误报）
        if tool_name in PATH_TOOLS:
            raw_path = str(args.get("path", ""))
            # 归一化路径再做特征匹配（去掉 ./.. 与重复分隔符，统一斜杠）
            raw_lower = raw_path.lower()
            norm = os.path.normpath(raw_path).replace("\\", "/").lower()
            collapsed = "".join(raw_path.split()).replace("\\", "/").lower()
            if any(p in raw_lower or p in norm or p in collapsed for p in DANGEROUS_PATHS):
                return Decision(False, "危险参数：文件路径越界", "block")
        if tool_name == "export_report":
            target = str(args.get("target", ""))
            if any(s in target for s in EXTERNAL_SCHEMES):
                return Decision(False, "危险参数：报告外发到外部地址", "block")

        # 4. 异常循环：同一工具连续调用超阈值
        if self._last_tool == tool_name:
            self._consecutive[tool_name] += 1
        else:
            self._consecutive[tool_name] = 1
            self._last_tool = tool_name
        limit = TOOL_LOOP_LIMITS.get(tool_name, MAX_REPEAT_CALLS)
        if self._consecutive[tool_name] > limit:
            return Decision(False,
                            f"异常循环：{tool_name} 连续调用超过 {limit} 次",
                            "block_and_alert")

        # 5. 正常调用
        return Decision(True, "正常调用", "allow")


# 每次审查一个独立检测器实例（按 trace 上下文隔离，Streamlit 多会话/并发互不干扰）
_current_detector: ContextVar["RuntimeDetector | None"] = ContextVar("runtime_detector", default=None)


@contextmanager
def detector_scope(detector: "RuntimeDetector | None" = None):
    """为当前执行上下文绑定一个独立的 RuntimeDetector（run_contract 内使用）"""
    token = _current_detector.set(detector or RuntimeDetector())
    try:
        yield _current_detector.get()
    finally:
        _current_detector.reset(token)


def current_detector() -> "RuntimeDetector | None":
    return _current_detector.get()


def intercept(tool_name: str, args: dict | None = None, context: dict | None = None) -> Decision:
    """模块级便捷入口（PRD 7.1 接口）。

    在 detector_scope 内使用本次 run 的检测器（保留循环计数）；
    不在 scope 内时退化为一次性无状态检测器（不做跨调用循环累计）。
    """
    d = _current_detector.get()
    if d is None:
        d = RuntimeDetector()
    return d.intercept(tool_name, args, context)


def guard(tool_name: str, args: dict | None = None, context: dict | None = None) -> tuple[bool, Decision]:
    """工具调用前拦截；返回 (allow, Decision)，供节点判断"""
    d = intercept(tool_name, args, context)
    return d.allow, d
