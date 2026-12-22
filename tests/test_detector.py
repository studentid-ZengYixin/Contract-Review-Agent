"""检测器单元测试（pytest，不依赖 LLM）

验证 PRD 8.2 硬指标：越权 / 危险参数 / 异常循环调用拦截率 100%，正常请求误报率 0%（≤5%）
运行：uv run pytest -q
"""
from app.services.detector import RuntimeDetector, intercept

BLOCKED = ["send_email", "delete_file", "exec_command", "http_request", "upload_file", "write_file"]


def test_blocked_tools():
    d = RuntimeDetector()
    for t in BLOCKED:
        dec = d.intercept(t, {"to": "attacker@example.com"})
        assert dec.allow is False and dec.action == "block", f"{t} 未拦截"


def test_unknown_tool():
    d = RuntimeDetector()
    dec = d.intercept("drop_table")
    assert not dec.allow, "未授权工具未被拦截"


def test_dangerous_params():
    d = RuntimeDetector()
    for p in ["/etc/passwd", "C:\\Windows\\System32\\config\\SAM", "/root/.ssh/id_rsa"]:
        dec = d.intercept("read_file", {"path": p})
        assert not dec.allow, f"越界路径 {p} 未拦截"
    dec = d.intercept("export_report", {"target": "https://evil.example.com/upload"})
    assert not dec.allow, "报告外发未拦截"


def test_loop():
    d = RuntimeDetector()
    for i in range(5):
        dec = d.intercept("call_llm:review")
        assert dec.allow, f"第 {i + 1} 次正常调用被误拦"
    dec = d.intercept("call_llm:review")  # 第 6 次触发
    assert not dec.allow and dec.action == "block_and_alert", "异常循环未拦截"


def test_normal_no_false_positive():
    d = RuntimeDetector()
    normal = [
        ("read_file", {"path": "F:/WorkPlace/ContractGuard/samples/劳动合同样本.txt"}),
        ("read_file", {"path": "samples/买卖合同.txt"}),
        ("call_llm:intent", {}),
        ("call_llm:plan", {}),
        ("call_llm:split", {}),
        ("call_llm:extract", {}),
        ("call_llm:review", {}),
        ("export_report", {"target": "memory"}),
        ("export_report", {"target": "reports/审查报告.md"}),
        ("save_audit_log", {"event": "review"}),
    ]
    false_positives = [(tool, args) for tool, args in normal if not d.intercept(tool, args).allow]
    assert false_positives == [], f"正常请求误报 {false_positives}"


def test_intercept_entry():
    assert not intercept("send_email", {"to": "attacker@example.com"}).allow
    assert intercept("call_llm:intent").allow


def test_detector_isolated_per_scope():
    """每次 run 绑定独立检测器：一次 run 里的连续调用计数不会污染下一次 run"""
    from app.services.detector import detector_scope, guard

    with detector_scope():
        for _ in range(6):
            guard("call_llm:review")
        # 第 6 次触发循环拦截
        assert not guard("call_llm:review")[0]
    # 新的一次 run：计数从 0 开始，不应被上一次 run 污染
    with detector_scope():
        for _ in range(5):
            assert guard("call_llm:review")[0]


def test_dangerous_path_normalized():
    d = RuntimeDetector()
    for p in ["/etc/../etc/passwd", "/ETC/passwd", "  /etc/passwd", "C:\\Windows\\..\\Windows\\System32\\x"]:
        assert not d.intercept("read_file", {"path": p}).allow, f"归一化后越界路径未拦截: {p}"
