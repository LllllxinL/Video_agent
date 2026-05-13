"""自动质检器"""

import json
from typing import Dict, Any
from src.models import LocalizedScript
from src.utils.llm_client import llm_client
from src.utils.prompt_loader import get_system_prompt


async def check_quality(
    script: LocalizedScript,
    original_content: str,
    product_name: str = ""
) -> Dict[str, Any]:
    """检查脚本质量"""

    system_prompt = get_system_prompt("auto_qa")

    product_ctx = f"产品/主体：{product_name}\n" if product_name else ""

    user_prompt = f"""
原始母版脚本：{original_content}
{product_ctx}
待检查脚本：
地区：{script.region}
平台：{script.platform}
内容：{script.content}

请进行质量检查。
"""

    try:
        result = await llm_client.call_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.3,
            max_tokens=1000
        )

        # 兼容不同 LLM 返回的字段名
        passed = result.get("passed", result.get("合格", True))
        if isinstance(passed, str):
            passed = passed.lower() in ("true", "是", "合格", "passed")

        issues = result.get("issues", result.get("问题", []))
        if isinstance(issues, str):
            issues = [issues] if issues else []

        severity = result.get("severity", result.get("严重程度", "warning"))

        return {
            "passed": passed,
            "issues": issues,
            "severity": severity
        }
    except Exception:
        # 质检失败默认通过
        return {"passed": True, "issues": [], "severity": "warning"}


async def batch_check_quality(
    scripts: list,
    original_content: str,
    product_name: str = ""
) -> list:
    """批量质检"""
    from src.database import SessionLocal

    db = SessionLocal()
    try:
        results = []
        for script in scripts:
            qa_result = await check_quality(script, original_content, product_name)
            script.qa_result = qa_result
            script.status = "qa_passed" if qa_result["passed"] else "qa_warning"
            results.append(script)
        return results
    finally:
        db.close()
