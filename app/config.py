"""全局配置：从 .env 读取，集中管理"""
import os

from dotenv import load_dotenv

load_dotenv()


class Settings:
    deepseek_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
    deepseek_base_url: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    deepseek_model: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    deepseek_temperature: float = float(os.getenv("DEEPSEEK_TEMPERATURE", "0"))
    deepseek_timeout: int = int(os.getenv("DEEPSEEK_TIMEOUT", "60"))
    audit_db_path: str = os.getenv("AUDIT_DB_PATH", "data/audit.db")

    # 费用估算单价（元 / 百万 tokens）；默认按 DeepSeek 官方价目高峰时段填写，可按实际调整
    price_input_per_m: float = float(os.getenv("DEEPSEEK_PRICE_INPUT_PER_M", "2.0"))
    price_cache_hit_per_m: float = float(os.getenv("DEEPSEEK_PRICE_CACHE_HIT_PER_M", "0.04"))
    price_output_per_m: float = float(os.getenv("DEEPSEEK_PRICE_OUTPUT_PER_M", "8.0"))

    # HTTP API 可选防护：API_KEY 非空时要求请求头 X-API-Key；RATE_LIMIT_PER_MINUTE > 0 时按客户端 IP 限流
    api_key: str = os.getenv("API_KEY", "")
    rate_limit_per_minute: int = int(os.getenv("RATE_LIMIT_PER_MINUTE", "0"))

    # 审查引擎（v2）：workflow = 8 节点固定流水线；agent = 模型 tool_calls 驱动的单 Agent 循环
    # 2026-12-28 M4 对比评测通过判定线（F1 93.77% vs 92.99%、平均 6.9 步、单份 ¥0.0186、0 降级），默认切 agent
    default_engine: str = os.getenv("DEFAULT_ENGINE", "agent")
    # Agent 主循环四道硬预算（超限降级回 workflow）
    agent_max_steps: int = int(os.getenv("AGENT_MAX_STEPS", "16"))
    agent_max_tool_calls: int = int(os.getenv("AGENT_MAX_TOOL_CALLS", "20"))
    agent_timeout_s: float = float(os.getenv("AGENT_TIMEOUT_S", "90"))
    agent_max_cost: float = float(os.getenv("AGENT_MAX_COST", "0.5"))
    agent_fallback_to_workflow: bool = os.getenv("AGENT_FALLBACK_TO_WORKFLOW", "true").strip().lower() in ("1", "true", "yes", "on")

    # 同合同结果缓存（默认关闭）：开启后相同合同 + 引擎 + 规则库指纹复用上次成功结果
    cache_enabled: bool = os.getenv("CACHE_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")
    cache_db_path: str = os.getenv("CACHE_DB_PATH", "data/cache.db")


settings = Settings()
