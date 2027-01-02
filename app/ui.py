"""ContractGuard Streamlit 演示界面（M5）

启动：
    uv run streamlit run app/ui.py
功能：
- 上传合同（txt / md / pdf / docx）或使用内置样本，一键审查
- 展示审查计划（plan）、风险清单（按等级）、反思重做次数、审查报告
- Markdown 报告导出下载
- 审计日志查询：任意一次审查的完整 trace（节点耗时 / 工具调用 / 检测器决策）
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _bootstrap_streamlit_if_needed() -> None:
    """在 IDE（VS Code / PyCharm 等）里直接点“运行” app/ui.py 时，自动改用 streamlit run 启动网页。

    正常情况下由 `streamlit run app/ui.py` 启动，此时 runtime.exists() 为 True，直接返回；
    若检测到服务已在 8501 运行，则只打开浏览器。
    """
    if __name__ != "__main__":
        return
    try:
        from streamlit import runtime
    except ImportError:
        print("[ContractGuard] 当前 Python 环境没有安装 streamlit，请先在项目目录执行 uv sync（或选用项目 .venv 解释器）。")
        raise SystemExit(1) from None
    if runtime.exists():
        return

    import socket
    import subprocess
    import time
    import webbrowser

    port = 8501
    with socket.socket() as sock:
        sock.settimeout(0.3)
        already_running = sock.connect_ex(("127.0.0.1", port)) == 0
    if already_running:
        print(f"[ContractGuard] 网页服务已在 http://localhost:{port} 运行，直接打开浏览器。")
        webbrowser.open(f"http://localhost:{port}")
        raise SystemExit(0)

    cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(Path(__file__).resolve()),
        "--server.port",
        str(port),
        "--server.address",
        "127.0.0.1",
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
    ]
    print(f"[ContractGuard] 检测到直接运行 app/ui.py，正在通过 streamlit run 启动网页：http://localhost:{port}")
    proc = subprocess.Popen(cmd, cwd=str(ROOT))
    for _ in range(120):
        time.sleep(0.5)
        if proc.poll() is not None:
            break
        with socket.socket() as sock:
            sock.settimeout(0.3)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                print(f"[ContractGuard] 已启动：http://localhost:{port}（在终端按 Ctrl+C 停止）")
                webbrowser.open(f"http://localhost:{port}")
                break
    raise SystemExit(proc.wait())


_bootstrap_streamlit_if_needed()

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from app.services import audit  # noqa: E402
from app.services.runner import run_contract  # noqa: E402

st.set_page_config(page_title="ContractGuard 合同审查 Agent", page_icon="⚖️", layout="wide")

LEVEL_BADGE = {"high": "🔴 高", "medium": "🟠 中", "low": "🟢 低"}
LEVEL_ORDER = {"high": 0, "medium": 1, "low": 2}


def _save_upload(file) -> Path:
    """把上传文件落到 uploads/（保留扩展名，文件名做安全处理）"""
    upload_dir = ROOT / "uploads"
    upload_dir.mkdir(exist_ok=True)
    safe_name = Path(file.name).name
    suffix = Path(safe_name).suffix.lower()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = upload_dir / f"{ts}_{Path(safe_name).stem[:40]}{suffix}"
    out.write_bytes(file.getvalue())
    return out


def _trace_df(events: list[dict]) -> pd.DataFrame:
    rows = []
    for e in events:
        rows.append({
            "时间": e.get("timestamp", ""),
            "节点": e.get("node_name", ""),
            "耗时(ms)": e.get("node_duration_ms"),
            "工具调用": e.get("tool_name", ""),
            "工具参数(脱敏)": e.get("tool_args", ""),
            "检测器决策": e.get("detector_decision", ""),
        })
    return pd.DataFrame(rows)


def _render_result(result: dict) -> None:
    if result.get("error"):
        st.error(f"审查失败：{result['error']}")
        st.caption(f"trace_id: {result.get('trace_id', '')}")
        return

    st.success(f"审查完成，耗时 {result.get('elapsed_ms', 0)} ms　|　trace_id: {result.get('trace_id', '')}")

    engine = result.get("engine", "workflow")
    engine_text = {"workflow": "workflow（固定流水线）", "agent": "agent（模型自主调工具）",
                   "agent_fallback": "agent 降级回 workflow"}.get(engine, engine)
    fallback_reason = result.get("fallback_reason")
    st.caption(f"引擎：{engine_text}　|　步数：{result.get('steps', 0)}　|　工具调用：{result.get('tool_calls', 0)} 次"
               + (f"　|　降级原因：{fallback_reason}" if fallback_reason else ""))

    risks = result.get("risks") or []
    high = sum(1 for r in risks if r.get("level") == "high")
    medium = sum(1 for r in risks if r.get("level") == "medium")
    low = sum(1 for r in risks if r.get("level") == "low")

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("合同类型", result.get("contract_type", "未知"))
    c2.metric("条款数", len(result.get("clauses") or []))
    c3.metric("风险点", f"{len(risks)}（高 {high} / 中 {medium} / 低 {low}）")
    c4.metric("反思重做次数", result.get("review_attempts", 0))
    c5.metric("端到端耗时(ms)", result.get("elapsed_ms", 0))

    usage = result.get("usage") or {}
    if usage:
        st.caption(
            f"LLM 调用 {usage.get('calls', 0)} 次　|　tokens：输入 {usage.get('prompt_tokens', 0)}"
            f"（缓存命中 {usage.get('cached_tokens', 0)}）/ 输出 {usage.get('completion_tokens', 0)}"
            f"　|　估算费用 ¥{usage.get('estimated_cost', 0):.4f}"
        )

    # 审查计划（plan 规划——Agent 感核心）
    plan = result.get("plan") or {}
    plan_title = "🧭 审查计划（agent 自主选择）" if engine in ("agent", "agent_fallback") else "🧭 审查计划（plan 节点自主规划）"
    with st.expander(plan_title, expanded=True):
        st.write("**重点审查维度**：", "、".join(plan.get("focus_dimensions") or []) or "（全量规则）")
        st.write("**启用规则**：", "、".join(plan.get("selected_rule_ids") or []) or "（未指定）")
        st.write("**规划理由**：", plan.get("reason") or "无")
        st.write(f"**类型识别置信度**：{result.get('type_confidence', '—')}")
        if result.get("rework_reason"):
            st.write("**最近一次反思重做原因**：", result["rework_reason"])

    # 风险清单
    st.subheader("⚠️ 风险清单")
    if risks:
        sorted_risks = sorted(risks, key=lambda r: LEVEL_ORDER.get(r.get("level", "low"), 3))
        for i, r in enumerate(sorted_risks, 1):
            badge = LEVEL_BADGE.get(r.get("level", "low"), r.get("level", ""))
            with st.expander(f"{badge} {i}. {r.get('risk_type', '')}（{r.get('clause_ref', '')}）", expanded=False):
                st.write("**条款原文**：", r.get("clause_text", ""))
                st.write("**风险说明**：", r.get("reason", ""))
                st.write("**法律依据**：", r.get("legal_basis", ""))
                st.write("**修改建议**：", r.get("suggestion", ""))
                st.write("**置信度**：", r.get("confidence", "—"))
        df = pd.DataFrame([
            {"等级": LEVEL_BADGE.get(r.get("level", "low"), r.get("level", "")),
             "风险类型": r.get("risk_type", ""), "条款位置": r.get("clause_ref", ""),
             "风险说明": r.get("reason", ""), "置信度": r.get("confidence")}
            for r in sorted_risks
        ])
        st.dataframe(df, width="stretch", hide_index=True)
    else:
        st.info("未发现明显风险点。")

    # 提取要素
    terms = result.get("terms") or {}
    if terms:
        with st.expander("📋 抽取要素"):
            st.dataframe(pd.DataFrame([{"要素": k, "内容": v} for k, v in terms.items()]),
                         width="stretch", hide_index=True)

    # 审查报告 + 导出
    st.subheader("📄 审查报告")
    report = result.get("report") or ""
    with st.container(border=True):
        st.markdown(report)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    st.download_button(
        "⬇️ 导出 Markdown 报告",
        data=report,
        file_name=f"合同审查报告_{result.get('trace_id', 'report')}.md",
        mime="text/markdown",
        key=f"dl_report_{result.get('trace_id', ts)}",
    )

    # 审计 trace
    with st.expander("🔍 审计日志（本次审查完整 trace）"):
        events = audit.query_trace(result.get("trace_id", ""))
        if events:
            st.dataframe(_trace_df(events), width="stretch", hide_index=True)
            st.caption(f"合同 hash：{result.get('contract_hash', '')}")
        else:
            st.write("暂无审计记录。")


def tab_review() -> None:
    st.header("上传合同，开始审查")
    st.caption("支持 PDF / Word(.docx) / 纯文本(.txt/.md)。审查全程经运行时检测器，全链路写入审计日志。")

    sample_files = sorted((ROOT / "samples").glob("*")) if (ROOT / "samples").exists() else []
    choice = st.radio("输入方式", ["上传文件", "内置样本"], horizontal=True)
    engine_label = st.radio(
        "审查引擎",
        ["agent（模型自主调工具，默认）", "workflow（固定 8 节点流水线）"],
        horizontal=True,
        help="agent：模型自己决定调用哪些工具、调用几次，超预算自动降级回 workflow；workflow：顺序写死、稳定可复现",
    )
    engine = "agent" if engine_label.startswith("agent") else "workflow"

    file_path = None
    uploaded = None
    if choice == "上传文件":
        uploaded = st.file_uploader("选择合同文件", type=["txt", "md", "pdf", "docx"])
        if uploaded is not None:
            file_path = _save_upload(uploaded)
    else:
        if sample_files:
            names = [p.name for p in sample_files]
            picked = st.selectbox("选择内置样本", names)
            file_path = str(ROOT / "samples" / picked)
        else:
            st.info("samples/ 目录下暂无样本")

    if st.button("🚀 开始审查", type="primary", disabled=file_path is None):
        with st.spinner("Agent 正在审查，请稍候……"):
            try:
                result = run_contract(file_path, engine=engine)
            except Exception as e:  # 配置缺失等前置异常
                result = {"error": f"{e}"}
        st.session_state["last_result"] = result

    if st.session_state.get("last_result"):
        st.divider()
        _render_result(st.session_state["last_result"])


def tab_history() -> None:
    st.header("审计日志 / 历史审查")
    traces = audit.list_traces(limit=50)
    if not traces:
        st.info("暂无审查记录。先到「审查合同」跑一次审查。")
        return

    options = {
        f"{t['started_at']} ｜ trace={t['trace_id']} ｜ {t['events']} 条事件": t["trace_id"]
        for t in traces
    }
    picked = st.selectbox("选择一次审查", list(options.keys()))
    tid = options[picked]
    events = audit.query_trace(tid)
    st.dataframe(_trace_df(events), width="stretch", hide_index=True)

    finals = [e for e in events if e.get("node_name") == "final"]
    if finals:
        try:
            detail = json.loads(finals[0]["detail"])
        except Exception:
            detail = {}
        if detail.get("error"):
            st.error(f"本次审查失败：{detail['error']}")
        st.caption(f"合同 hash：{finals[0].get('contract_hash', '')}　|　总耗时 {detail.get('elapsed_ms', '—')} ms")
        if detail.get("report"):
            st.subheader("📄 最终报告")
            with st.container(border=True):
                st.markdown(detail["report"])


def main() -> None:
    st.title("⚖️ ContractGuard 合同审查 Agent")
    st.caption("会规划 plan · 会反思 reflect · 有护栏 detector · 能量化 eval")
    t1, t2 = st.tabs(["审查合同", "审计日志 / 历史"])
    with t1:
        tab_review()
    with t2:
        tab_history()
    st.divider()
    st.caption("免责声明：本工具输出由 AI 辅助生成，仅供合同初审参考，不构成法律意见。"
               "上传的合同文件仅保存在本机 uploads/ 目录，审计记录存于本机 SQLite（data/audit.db），不会外传。")


main()
