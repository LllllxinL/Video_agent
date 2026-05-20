"""Seedance 提示词安全兜底（纯规则，无 LLM 调用）

新架构（第三阶段 v2）：
- LLM 已直接产出标签式时间轴格式的 seedance_prompt
- 本模块只做：合规清洗 + 约束校验补全 + 长度告警
- 不再做任何格式转换、内容翻译或标签组装
"""

import re
from typing import Optional

from src.models import LocalizedScript, ScriptDraft


# ── 场景类型 → cameraFixed 映射 ──
# 产品/教学/通用 默认固定镜头（质量最稳）
# 舞蹈/生活/剧情 允许镜头运动（由提示词具体控制）
_CAMERA_FIXED_MAP: dict[str, bool] = {
    "commerce": True,
    "product": True,
    "education": True,
    "demo": True,
    "generic": True,
    "dance": False,
    "action": False,
    "lifestyle": False,
    "vlog": False,
    "drama": False,
    "story": False,
    "entertainment": False,
}


def _resolve_camera_fixed(scene_type: str) -> bool:
    """按场景类型自动决定 cameraFixed。未知类型默认 True（安全优先）。"""
    if not scene_type:
        return True
    return _CAMERA_FIXED_MAP.get(scene_type.lower(), True)


# ── 合规替换表：真人/明星/网红 → 合规 Token ──
_REAL_PERSON_PATTERNS: dict[str, str] = {
    r"宋慧乔": "[虚拟数字人]",
    r"朴信惠": "[虚拟数字人]",
    r"全智贤": "[虚拟数字人]",
    r"李英爱": "[虚拟数字人]",
    r"金高银": "[虚拟数字人]",
    r"韩素希": "[虚拟数字人]",
    r"张元英": "[虚拟数字人]",
    r"Jennie": "[虚拟数字人]",
    r"Lisa": "[虚拟数字人]",
    r"IU\b": "[虚拟数字人]",
    r"林志玲": "[虚拟数字人]",
    r"蔡依林": "[虚拟数字人]",
    r"王心凌": "[虚拟数字人]",
    r"真实[的]?韩国(美女|博主|网红|模特|主播)": "[虚拟数字人]",
    r"真实[的]?亚洲(美女|博主|网红|模特|主播)": "[虚拟数字人]",
    r"真人(博主|网红|模特|主播)": "[虚拟数字人]",
    r"真实人物": "[虚拟数字人]",
    r"真实人脸": "[虚拟数字人]",
    r"明星同款": "[虚拟数字人] 同款风格",
    r"网红同款": "[虚拟数字人] 同款风格",
}

# ── 约束词兜底（如果 LLM 输出末尾缺少约束块，自动追加）──
_FALLBACK_CONSTRAINTS = (
    "画面稳定无抖动，4K超高清，电影质感，"
    "面部稳定不变形，五官清晰，人体结构正常，"
    "比例自然，动作自然流畅不僵硬"
)

# ── 提示词最大长度（字符数，超过此值告警）──
MAX_PROMPT_CHARS = 800


def compliance_clean(text: str) -> str:
    """合规清洗：替换真人/明星/网红名称为合规 Token"""
    cleaned = text
    for pattern, replacement in _REAL_PERSON_PATTERNS.items():
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
    return cleaned


def ensure_constraints(text: str) -> str:
    """确保末尾有 [约束] 块，没有则自动追加"""
    if "[约束]" in text or "【约束】" in text:
        return text
    return f"{text}\n\n[约束] {_FALLBACK_CONSTRAINTS}"


def check_length(text: str) -> Optional[str]:
    """长度检查，超过阈值返回告警信息"""
    if len(text) > MAX_PROMPT_CHARS:
        return f"提示词长度 {len(text)} 字，超过建议上限 {MAX_PROMPT_CHARS} 字"
    return None


class SeedancePromptFormatter:
    """Seedance 提示词安全处理器（纯规则，无 LLM）"""

    def __init__(
        self,
        model: str = "doubao-seedance-2-0-260128",
        resolution: str = "720p",
        watermark: bool = False,
    ):
        self.model = model
        self.resolution = resolution
        self.watermark = watermark

    def format(
        self,
        script: LocalizedScript | ScriptDraft,
        region: str = "",
        platform: str = "",
        fixed_duration: Optional[int] = None,
    ) -> dict:
        """安全处理：合规清洗 + 约束补全 + 长度检查，返回可直接送 Seedance 的格式。

        不改动 LLM 产出的标签式时间轴内容本身。
        """
        raw = (script.seedance_prompt if hasattr(script, "seedance_prompt") and script.seedance_prompt
               else getattr(script, "visual_prompt", ""))

        # Step 1: 合规清洗
        cleaned = compliance_clean(raw)

        # Step 2: 约束补全
        final = ensure_constraints(cleaned)

        # Step 3: 长度检查
        length_warning = check_length(final)

        # 确定 duration
        if fixed_duration is not None:
            duration = fixed_duration
        elif hasattr(script, "api_params") and script.api_params:
            duration = script.api_params.get("duration", 9)
        else:
            duration = 9

        # cameraFixed 参数在 t2v 模式下不被 Seedance 支持（仅 i2v/r2v 可能有效）。
        # motion control 完全通过提示词层面实现，不在 API 层注入 camera_fixed。
        scene_type = ""
        if hasattr(script, "scene_type"):
            scene_type = script.scene_type or ""

        api_params = {
            "model": self.model,
            "duration": duration,
            "ratio": "9:16",
            "resolution": self.resolution,
            "generate_audio": False,
            "watermark": self.watermark,
        }

        return {
            "content": [{"type": "text", "text": final}],
            "api_params": api_params,
            "metadata": {
                "character_tokens": _extract_tokens(cleaned),
                "length": len(final),
                "length_warning": length_warning,
                "scene_type": scene_type,
            },
        }


def _extract_tokens(text: str) -> list[str]:
    """提取文中使用的合规 Token"""
    tokens = []
    if "[虚拟数字人]" in text:
        tokens.append("[虚拟数字人]")
    return tokens
