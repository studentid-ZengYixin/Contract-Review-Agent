"""统一审查入口：一次审查 = 一个 trace（CLI / Streamlit / API 共用）

engine：
- workflow（默认）：8 节点固定流水线（app/agent/graph.py）
- agent：模型 tool_calls 驱动的单 Agent 循环（app/agent/agent_loop.py）；
  超预算 / 连续被拦截 / 运行异常时降级回 workflow，结果标 engine=agent_fallback 并记 fallback_reason
"""
import time

from app.agent.agent_loop import run_agent_loop
from app.agent.graph import build_graph
from app.config import settings
from app.services import audit, cache
from app.services.detector import detector_scope
from app.services.usage import usage_scope, usage_summary

ENGINES = ("workflow", "agent")
WORKFLOW_NODES = 8  # parse / intent / plan / split / extract / review / reflect / report

_graph = None


def get_graph():
    """编译后的图单例（Streamlit 侧复用，避免每次重建）"""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


def _run_workflow(file_path: str, graph) -> dict:
    return dict((graph or get_graph()).invoke({"file_path": file_path}))


def _make_fallback(file_path: str, graph):
    """agent 降级回调：跑旧 workflow。

    用独立检测器实例（detector_scope 嵌套）：agent 阶段累计的连续调用计数不能误伤回退流程。
    """
    def _fallback(reason: str) -> dict:
        with detector_scope():
            return _run_workflow(file_path, graph)
    return _fallback


def run_contract(file_path: str, graph=None, engine: str | None = None) -> dict:
    """执行一次完整审查，返回最终 state（附 trace_id / contract_hash / elapsed_ms / engine）

    engine 优先级：显式传参 > DEFAULT_ENGINE（默认 agent）；显式传 graph（workflow 专用）且未传 engine 时按 workflow。
    """
    default_engine = "workflow" if graph is not None else settings.default_engine
    engine = (engine or default_engine or "workflow").strip().lower()
    if engine not in ENGINES:
        raise ValueError(f"未知引擎：{engine}（可选：{' / '.join(ENGINES)}）")

    contract_hash = audit.contract_hash_of(file_path)
    # 同合同结果缓存（默认关闭）：命中直接返回上次成功结果，标 cached=True，保留原 trace_id
    cached = cache.get_cached(contract_hash, engine)
    if cached is not None:
        cached["cached"] = True
        return cached
    tid = audit.new_trace_id()
    t0 = time.perf_counter()
    with audit.trace_scope(tid), detector_scope(), usage_scope():
        audit.log_start(contract_hash)
        try:
            if engine == "agent":
                fallback = _make_fallback(file_path, graph) if settings.agent_fallback_to_workflow else None
                result = run_agent_loop(file_path, fallback=fallback)
            else:
                result = _run_workflow(file_path, graph)
                result["engine"] = "workflow"
                result["steps"] = WORKFLOW_NODES
                result["tool_calls"] = 0
        except Exception as e:  # 兜底：任何未捕获异常都转成 error，不中断调用方
            result = {"error": f"运行异常：{e}"}
        elapsed = (time.perf_counter() - t0) * 1000
        usage = usage_summary()
        extra = {k: result[k] for k in ("engine", "steps", "tool_calls", "fallback_reason") if result.get(k) is not None}
        audit.log_final(contract_hash, result.get("report") or "",
                        result.get("error") or "", elapsed, usage=usage, extra=extra)
    result["trace_id"] = tid
    result["contract_hash"] = contract_hash
    result["elapsed_ms"] = round(elapsed, 1)
    result["usage"] = usage
    cache.put_cached(contract_hash, engine, result)
    return result
