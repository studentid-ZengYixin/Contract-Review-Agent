"""测试入口：审一份合同并打印报告

用法：
    uv run python run.py samples/劳动合同样本.txt
    uv run python run.py samples/劳动合同样本.txt --out report.md   # 同时导出 Markdown
"""
import sys
from pathlib import Path

from app.services.runner import run_contract


def main():
    args = [a for a in sys.argv[1:]]
    if not args or args[0].startswith("--"):
        print("用法: uv run python run.py <合同文件路径> [--out 报告路径.md]")
        sys.exit(1)
    path = args[0]
    out_path = None
    if "--out" in args:
        idx = args.index("--out")
        if idx + 1 < len(args):
            out_path = args[idx + 1]

    result = run_contract(path)
    if result.get("error"):
        print("【错误】", result["error"])
        sys.exit(1)
    print(result["report"])
    print(f"\n---\ntrace_id: {result['trace_id']} | 耗时: {result['elapsed_ms']} ms")
    if out_path:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(result["report"], encoding="utf-8")
        print(f"报告已导出: {out_path}")


if __name__ == "__main__":
    main()
