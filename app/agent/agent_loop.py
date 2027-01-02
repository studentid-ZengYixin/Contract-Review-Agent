"""Agent 主循环（v2）：模型的 tool_calls 驱动流程，代码只做护栏 / 预算 / 兜底

与 v1 workflow（app/agent/graph.py）的区别：
- v1：8 个节点顺序由代码写死（parse→intent→plan→split→extract→review→reflect→report）；
- v2：主循环每轮调用模型，模型自己决定调用哪个工具、调用几次、何时结束；
  代码只做四件事：调模型、每次工具调用前过检测器、记录审计与用量、超预算时降级回 workflow。

终止与兜底写死在代码里：
- `save_report` 成功是唯一正常终点；
- 四道硬上限：步数 / 工具调用数 / 超时 / 费用；
- 连续被检测器拦截 3 次、模型不调工具、超过最大步数、运行异常 → 降级回 workflow（engine=agent_fallback）。
"""
import time

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from app.agent.tools import TOOL_SCHEMAS, ToolBox, build_chains, dumps_summary, execute_tool
from app.config import settings
from app.llm import get_llm
from app.services import audit
from app.services.detector import guard
from app.services.usage import record_usage, usage_summary

MAX_BLOCKED_STREAK = 3  # 连续被检测器拦截多少次直接降级

AGENT_SYSTEM_PROMPT = """你是 ContractGuard 合同审查 Agent 的调度者。你有一组工具，需要自己决定调用顺序与次数，独立完成一份合同的审查。

建议流程（非硬性，可按合同情况调整）：
read_contract → classify_contract → list_rules → split_clauses → extract_terms → review_risks → check_quality → save_report

硬性要求：
1. 只依据工具返回的信息做判断，不臆造合同内容；风险点只能来自 review_risks 的结果。
2. review_risks 的 rule_ids 必须来自 list_rules 的返回。可以分批审查（按规则子集或 clause_refs），多次调用结果会自动合并去重。
3. check_quality 返回 ok=false 时，按 reasons 重做对应步骤（例如重新 split_clauses / extract_terms / review_risks），最多重试 2 次；仍不通过也调用 save_report 结束。
4. 审查完成后必须调用 save_report 结束任务；不要在正文里输出长篇报告。
5. 工具返回 error 时先读错误信息再调整，不要重复同样的失败调用；工具返回 blocked 表示被安全检测器拦截，不要尝试绕过。
6. 预算：最多 {max_steps} 步、{max_tool_calls} 次工具调用；超限会被强制终止并降级。"""


def _extract_text(content) -> str:
    """把 AIMessage.content（可能是 str 或多段 list）统一成字符串"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text", "")))
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(content)


def _over_budget(started: float, timeout_s: float, max_cost: float) -> str:
    """超时 / 费用两道预算检查；返回超限原因，未超限返回空串"""
    if timeout_s and timeout_s > 0 and (time.monotonic() - started) > timeout_s:
        return f"超时（超过 {timeout_s:g}s）"
    if max_cost and max_cost > 0:
        cost = float(usage_summary().get("estimated_cost") or 0.0)
        if cost > max_cost:
            return f"费用超限（¥{cost:.3f} > ¥{max_cost:g}）"
    return ""


def _finalize(state: dict, steps: int, calls: int) -> dict:
    """正常收尾：save_report 成功后的结果（engine=agent）"""
    result = dict(state)
    result["engine"] = "agent"
    result["steps"] = steps
    result["tool_calls"] = calls
    return result


def _degrade(state: dict, reason: str, fallback, steps: int, calls: int) -> dict:
    """降级：调用回退引擎（旧 workflow），保留 agent 阶段的步数/调用数与降级原因"""
    base = {"engine": "agent_fallback", "fallback_reason": reason, "steps": steps, "tool_calls": calls}
    if fallback is None:
        return {**base, "file_path": state.get("file_path", ""), "error": f"Agent 降级且未启用回退引擎：{reason}"}
    try:
        res = dict(fallback(reason) or {})
    except Exception as e:  # 回退引擎也失败：返回错误结果，不抛裸异常
        return {**base, "error": f"Agent 降级后回退引擎也失败（{type(e).__name__}）：{e}"}
    res.update(base)
    return res


def run_agent_loop(file_path: str, llm=None, box: ToolBox | None = None, fallback=None,
                   max_steps: int | None = None, max_tool_calls: int | None = None,
                   timeout_s: float | None = None, max_cost: float | None = None) -> dict:
    """运行单 Agent 主循环，返回最终 state（含 engine / steps / tool_calls）。

    参数（测试可注入，生产走默认）：
    - llm：聊天模型（需支持 bind_tools）；默认 get_llm()
    - box：工具依赖容器（4 条结构化链 + 规则库）；默认用同一个 llm 构建
    - fallback：降级回调 fallback(reason) -> workflow 结果 dict；None 表示不降级
    - max_steps / max_tool_calls / timeout_s / max_cost：四道硬预算；默认取 settings.AGENT_*
    """
    max_steps = settings.agent_max_steps if max_steps is None else max_steps
    max_tool_calls = settings.agent_max_tool_calls if max_tool_calls is None else max_tool_calls
    timeout_s = settings.agent_timeout_s if timeout_s is None else timeout_s
    max_cost = settings.agent_max_cost if max_cost is None else max_cost

    llm = llm if llm is not None else get_llm()
    box = box if box is not None else ToolBox(build_chains(llm))

    state: dict = {"file_path": file_path}
    steps = 0
    calls = 0
    blocked_streak = 0
    started = time.monotonic()

    try:
        bound = llm.bind_tools(TOOL_SCHEMAS)
        messages = [
            SystemMessage(content=AGENT_SYSTEM_PROMPT.format(max_steps=max_steps, max_tool_calls=max_tool_calls)),
            HumanMessage(content=f"请审查这份合同：{file_path}"),
        ]

        for step in range(1, max_steps + 1):
            steps = step
            t0 = time.perf_counter()
            ai = bound.invoke(messages)  # 主循环每次模型调用都计入 usage
            record_usage(ai)
            tool_calls = list(getattr(ai, "tool_calls", None) or [])
            audit.log_agent_step(step, _extract_text(getattr(ai, "content", "")), tool_calls,
                                 (time.perf_counter() - t0) * 1000)
            messages.append(ai)

            if not tool_calls:
                # 模型没调工具：已出报告则收尾，否则视为偏离任务，降级
                if state.get("report"):
                    return _finalize(state, steps, calls)
                return _degrade(state, "模型未调用工具", fallback, steps, calls)

            for call in tool_calls:
                calls += 1
                if calls > max_tool_calls:
                    return _degrade(state, f"工具调用数超过上限（{max_tool_calls}）", fallback, steps, calls - 1)
                over = _over_budget(started, timeout_s, max_cost)
                if over:
                    return _degrade(state, over, fallback, steps, calls)

                name = str(call.get("name") or "")
                args = call.get("args") if isinstance(call.get("args"), dict) else {}
                call_id = str(call.get("id") or f"call_{step}_{calls}")

                # 护栏：每次工具调用前过运行时检测器；拦截结果回灌给模型，让它自己改道
                allow, decision = guard(name, args)
                if not allow:
                    blocked_streak += 1
                    messages.append(ToolMessage(
                        content=dumps_summary({"error": f"被检测器拦截：{decision.reason}"}),
                        tool_call_id=call_id, name=name,
                    ))
                    if blocked_streak >= MAX_BLOCKED_STREAK:
                        return _degrade(state, f"连续被检测器拦截 {blocked_streak} 次（最近：{decision.reason}）",
                                        fallback, steps, calls)
                    continue
                blocked_streak = 0

                try:
                    out = execute_tool(name, args, state, box)
                except Exception as e:  # 工具异常不崩：转成工具错误回灌，模型可改道
                    out = {"error": f"工具执行异常（{type(e).__name__}）：{e}"}
                messages.append(ToolMessage(content=dumps_summary(out), tool_call_id=call_id, name=name))

                if name == "save_report" and not out.get("error"):
                    return _finalize(state, steps, calls)  # 唯一正常终点

        return _degrade(state, f"超过最大步数（{max_steps}）", fallback, steps, calls)
    except Exception as e:  # 模型调用失败等未预期异常：降级，不中断调用方
        return _degrade(state, f"Agent 运行异常（{type(e).__name__}）：{e}", fallback, steps, calls)
