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


settings = Settings()
