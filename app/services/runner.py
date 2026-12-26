"""统一审查入口：一次审查 = 一个 trace（CLI / Streamlit 共用）"""
import time

from app.agent.graph import build_graph
from app.services import audit
from app.services.detector import detector_scope
from app.services.usage import usage_scope, usage_summary

_graph = None


def get_graph():
    """编译后的图单例（Streamlit 侧复用，避免每次重建）"""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


def run_contract(file_path: str, graph=None) -> dict:
    """执行一次完整审查，返回最终 state（附 trace_id / contract_hash / elapsed_ms）"""
    tid = audit.new_trace_id()
    contract_hash = audit.contract_hash_of(file_path)
    graph = graph or get_graph()
    t0 = time.perf_counter()
    with audit.trace_scope(tid), detector_scope(), usage_scope():
        audit.log_start(contract_hash)
        try:
            result = dict(graph.invoke({"file_path": file_path}))
        except Exception as e:  # 兜底：任何未捕获异常都转成 error，不中断调用方
            result = {"error": f"运行异常：{e}"}
        elapsed = (time.perf_counter() - t0) * 1000
        usage = usage_summary()
        audit.log_final(contract_hash, result.get("report") or "",
                        result.get("error") or "", elapsed, usage=usage)
    result["trace_id"] = tid
    result["contract_hash"] = contract_hash
    result["elapsed_ms"] = round(elapsed, 1)
    result["usage"] = usage
    return result
