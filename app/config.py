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


settings = Settings()
