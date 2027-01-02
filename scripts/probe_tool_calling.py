"""M0 前置验证：确认当前 DeepSeek 模型支持 bind_tools / tool_calls（会调用真实 API，费用约 ¥0.001）

用法（在项目根目录）：
    .venv/Scripts/python.exe scripts/probe_tool_calling.py
    .venv/Scripts/python.exe scripts/probe_tool_calling.py --parallel   # 额外验证一次返回多个 tool_calls

验证内容：
1. 模型收到工具定义后返回可解析的 AIMessage.tool_calls（name / args / id）
2. 工具结果以 ToolMessage 回灌后，模型能继续完成回答（或继续调工具）
3. --parallel：一次要求查两个城市，确认是否支持并行 tool_calls（不支持也不影响主循环：主循环逐个处理）

只打印工具名与参数，不打印密钥；不写审计库、不改任何数据。
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage  # noqa: E402

from app.config import settings  # noqa: E402
from app.llm import get_llm  # noqa: E402

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询指定城市今天的天气",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string", "description": "城市名，如 北京"}},
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_time",
            "description": "查询指定城市当前时间",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string", "description": "城市名，如 北京"}},
                "required": ["city"],
            },
        },
    },
]


def _calls(ai) -> list[dict]:
    return [{"name": c.get("name"), "args": c.get("args"), "id": c.get("id")} for c in (ai.tool_calls or [])]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parallel", action="store_true", help="额外验证一次返回多个 tool_calls")
    args = parser.parse_args()

    if not settings.deepseek_api_key:
        print("未配置 DEEPSEEK_API_KEY（.env），无法调用真实 API。")
        return 2

    print(f"model={settings.deepseek_model} base_url={settings.deepseek_base_url}")
    bound = get_llm().bind_tools(TOOLS)
    ok = True

    # 1) 单工具调用
    messages = [
        SystemMessage(content="你是助手。需要查天气或时间时必须调用工具，不要自己编造结果。"),
        HumanMessage(content="帮我查一下北京现在的天气。"),
    ]
    t0 = time.perf_counter()
    ai = bound.invoke(messages)
    ms = (time.perf_counter() - t0) * 1000
    calls = _calls(ai)
    print(f"\n[1] 首轮 tool_calls（{ms:.0f} ms）：{calls}")
    print(f"    content={str(ai.content)[:120]!r}")
    if not calls:
        print("    ✗ 未返回 tool_calls —— 当前模型/接口不支持 function calling，主循环方案需调整")
        return 1
    print("    ✓ 返回了可解析的 tool_calls")

    # 2) 回灌工具结果后继续
    call = ai.tool_calls[0]
    messages.append(ai)
    messages.append(ToolMessage(content='{"weather": "晴", "temperature": "25℃"}', tool_call_id=call["id"]))
    ai2 = bound.invoke(messages)
    calls2 = _calls(ai2)
    print(f"\n[2] 回灌 ToolMessage 后：tool_calls={calls2} content={str(ai2.content)[:120]!r}")
    if calls2 or ai2.content:
        print("    ✓ 模型能消费工具返回（继续调工具或给出最终回答）")
    else:
        print("    ✗ 回灌后既无回答也无工具调用")
        ok = False

    # 3) 并行调用（可选）
    if args.parallel:
        messages3 = [
            SystemMessage(content="你是助手。需要查天气时必须调用工具，不要自己编造结果。可以一次查多个城市。"),
            HumanMessage(content="同时查一下北京和上海的天气。"),
        ]
        ai3 = bound.invoke(messages3)
        calls3 = _calls(ai3)
        print(f"\n[3] 并行调用验证：tool_calls 数量={len(calls3)} {calls3}")
        if len(calls3) >= 2:
            print("    ✓ 支持一次返回多个 tool_calls（主循环按顺序逐个处理）")
        else:
            print("    ⚠ 只返回了 1 个 tool_call（可能分多轮调用；主循环不依赖并行，仍可工作）")

    print(f"\n结论：{'M0 通过，可以进入真实模型调通（M3）' if ok else 'M0 有失败项，先排查接口兼容性'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
