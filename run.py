"""测试入口：审一份合同并打印报告

用法：
    uv run python run.py samples/劳动合同样本.txt
"""
import sys

from app.agent.graph import build_graph


def main():
    if len(sys.argv) < 2:
        print("用法: uv run python run.py <合同文件路径>")
        sys.exit(1)
    path = sys.argv[1]
    graph = build_graph()
    result = graph.invoke({"file_path": path})
    if result.get("error"):
        print("【错误】", result["error"])
        sys.exit(1)
    print(result["report"])


if __name__ == "__main__":
    main()
