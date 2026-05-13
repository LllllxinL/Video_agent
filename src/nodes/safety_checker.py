"""安全预检器"""

from typing import Dict, Any
from src.utils.llm_client import llm_client
from src.utils.prompt_loader import get_system_prompt


async def check_safety(prompt: str) -> Dict[str, Any]:
    """检查视频生成 Prompt 是否合规"""

    system_prompt = get_system_prompt("safety_checker")

    user_prompt = f"""
待检查的视频生成Prompt：
{prompt}

请判断该Prompt是否安全合规。
"""

    try:
        result = await llm_client.call_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.1,
            max_tokens=500
        )

        # 兼容不同 LLM 返回的字段名
        safe = result.get("safe", result.get("安全", True))
        if isinstance(safe, str):
            safe = safe.lower() in ("true", "是", "安全", "safe")

        reason = result.get("reason", result.get("原因", ""))

        return {
            "safe": safe,
            "reason": reason
        }
    except Exception:
        # 预检失败默认安全
        return {"safe": True, "reason": "预检异常，默认放行"}
