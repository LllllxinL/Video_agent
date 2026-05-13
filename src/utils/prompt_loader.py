"""Prompt 加载器"""

import yaml
from pathlib import Path
from typing import Dict, Any

PROMPTS_DIR = Path(__file__).parent.parent.parent / "prompts"


def load_prompt(name: str) -> Dict[str, Any]:
    """加载指定的 Prompt YAML 文件"""
    file_path = PROMPTS_DIR / f"{name}.yaml"
    if not file_path.exists():
        raise FileNotFoundError(f"Prompt 文件不存在: {file_path}")

    with open(file_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def format_prompt(prompt_config: Dict[str, Any], **variables) -> str:
    """用变量填充 Prompt 模板"""
    system = prompt_config.get("system", "")

    # 构建用户消息（将变量以 key: value 的形式组织）
    var_text = "\n".join([f"{k}: {v}" for k, v in variables.items()])

    return system, var_text


def get_system_prompt(name: str) -> str:
    """获取指定 Prompt 的 system 部分"""
    config = load_prompt(name)
    return config.get("system", "")
