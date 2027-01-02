"""测试入口：审一份合同并打印报告

用法：
    uv run python run.py samples/劳动合同样本.txt
    uv run python run.py samples/劳动合同样本.txt --out report.md   # 同时导出 Markdown
    uv run python run.py samples/劳动合同样本.txt --engine agent    # 用 Agent 引擎（默认 workflow）
"""
import sys
from pathlib import Path

from app.services.runner import run_contract


def _opt(args: list[str], name: str) -> str | None:
    """取 --name 后面的参数值"""
    if name in args:
        idx = args.index(name)
        if idx + 1 < len(args):
            return args[idx + 1]
    return None


def main():
    args = [a for a in sys.argv[1:]]
    if not args or args[0].startswith("--"):
        print("用法: uv run python run.py <合同文件路径> [--out 报告路径.md] [--engine workflow|agent]")
        sys.exit(1)
    path = args[0]
    out_path = _opt(args, "--out")
    engine = (_opt(args, "--engine") or "").strip().lower() or None
    if engine and engine not in ("workflow", "agent"):
        print(f"未知引擎：{engine}（可选：workflow / agent）")
        sys.exit(1)

    result = run_contract(path, engine=engine)
    if result.get("error"):
        print("【错误】", result["error"])
        sys.exit(1)
    print(result["report"])
    print(f"\n---\ntrace_id: {result['trace_id']} | 引擎: {result.get('engine', 'workflow')}"
          f" | 步数: {result.get('steps', 0)} | 工具调用: {result.get('tool_calls', 0)}"
          f" | 耗时: {result['elapsed_ms']} ms")
    usage = result.get("usage") or {}
    if usage:
        print(f"LLM 调用: {usage.get('calls', 0)} 次 | tokens: 输入 {usage.get('prompt_tokens', 0)}"
              f"（缓存命中 {usage.get('cached_tokens', 0)}）/ 输出 {usage.get('completion_tokens', 0)}"
              f" | 估算费用: ¥{usage.get('estimated_cost', 0):.4f}")
    if out_path:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(result["report"], encoding="utf-8")
        print(f"报告已导出: {out_path}")


if __name__ == "__main__":
    main()
