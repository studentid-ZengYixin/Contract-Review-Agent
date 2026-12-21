"""规则库加载：内置 JSON 规则，可热更新（改 JSON 不改代码）"""
import json
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent.parent / "data" / "rules.json"


def load_rules() -> list:
    """加载风险规则库，返回规则列表"""
    with open(RULES_PATH, encoding="utf-8") as f:
        return json.load(f)
