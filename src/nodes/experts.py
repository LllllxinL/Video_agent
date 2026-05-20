"""专家系统：地区适配 + 平台参数

新架构（第三阶段 v2）：
- Step 4: 地区适配（culture_skills/{region}.yaml）→ 本地化 seedance_prompt
- Step 5: 平台参数确定（无 LLM 调用，只产 api_params）
- seedance_prompt 是以标签式时间轴格式存储的纯文本，本地化时保持标签结构
"""

import asyncio
from typing import Optional

from src.models import ScriptDraft, LocalizedScript
from src.utils.llm_client import llm_client
from src.utils.prompt_loader import load_prompt
from config.parameter_defaults import PLATFORM_RATIO_MAP, DEFAULT_PARAMS


_VALID_REGIONS = {"korea", "taiwan"}
MAX_COMBO_LIMIT = 30


async def localize_to_region(draft: ScriptDraft, region: str) -> dict:
    """Step 4: 地区适配（调用 culture_skills/{region}.yaml）

    输入 draft（含 seedance_prompt 标签式时间轴文本），LLM 产出本地化版本。

    返回 dict {content, seedance_prompt, style_tags}。
    """
    if region not in _VALID_REGIONS:
        return {
            "content": draft.content,
            "seedance_prompt": draft.seedance_prompt,
            "style_tags": [],
        }

    config = load_prompt(f"culture_skills/{region}")
    system_prompt = config.get("system", "")
    output_format = config.get("output_format", "")

    user_prompt = (
        f"叙事摘要：{draft.content}\n"
        f"母版 seedance_prompt：\n{draft.seedance_prompt}\n"
    )
    if output_format:
        user_prompt = f"{user_prompt}\n\n{output_format}"

    try:
        result = await llm_client.call_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.6,
            max_tokens=3000,
        )
    except Exception:
        return {
            "content": draft.content,
            "seedance_prompt": draft.seedance_prompt,
            "style_tags": [],
        }

    content = str(result.get("content") or "").strip() or draft.content
    # 兼容 LLM 返回字段名不稳定（localized_prompt / seedance_prompt / prompt）
    seedance_prompt = (
        str(result.get("seedance_prompt") or result.get("localized_prompt") or result.get("prompt") or "").strip()
        or draft.seedance_prompt
    )

    style_tags = result.get("style_tags") or []
    if not isinstance(style_tags, list):
        style_tags = [str(style_tags)]
    style_tags = [str(t).strip() for t in style_tags if str(t).strip()]

    return {
        "content": content,
        "seedance_prompt": seedance_prompt,
        "style_tags": style_tags,
    }


def build_api_params(
    platform: str,
    duration: int,
    resolution: Optional[str] = None,
    user_override: Optional[dict] = None,
) -> dict:
    """Step 5: 平台参数确定（无 LLM）"""
    params = {
        "ratio": PLATFORM_RATIO_MAP.get(platform, "9:16"),
        "duration": duration,
        "resolution": resolution or DEFAULT_PARAMS["resolution"],
        "watermark": DEFAULT_PARAMS["watermark"],
        "seed": DEFAULT_PARAMS["seed"],
        "generate_audio": DEFAULT_PARAMS["generate_audio"],
        "camera_fixed": DEFAULT_PARAMS["camera_fixed"],
    }
    if user_override:
        params.update(user_override)
    return params


async def process_variant(
    draft: ScriptDraft,
    variant_index: int,
    region: str,
    platform: str,
    duration: int,
    resolution: Optional[str] = None,
    user_override: Optional[dict] = None,
) -> LocalizedScript:
    """处理一个 (region, platform) 变体"""
    localized = await localize_to_region(draft, region)
    api_params = build_api_params(platform, duration, resolution, user_override)

    return LocalizedScript(
        variant_index=variant_index,
        region=region,
        platform=platform,
        content=localized["content"],
        seedance_prompt=localized["seedance_prompt"],
        scene_type=draft.scene_type or "",
        reference_images=list(draft.reference_images),
        reference_videos=list(draft.reference_videos),
        reference_audios=list(draft.reference_audios),
        style_tags=localized["style_tags"],
        api_params=api_params,
        metadata=draft.metadata or {},
        status="pending",
    )


async def generate_all_variants(
    draft: ScriptDraft,
    n: int = 1,
    regions: Optional[list[str]] = None,
    platforms: Optional[list[str]] = None,
    duration: int = 9,
    resolution: Optional[str] = None,
    user_override: Optional[dict] = None,
) -> list[LocalizedScript]:
    """批量生成所有 (variant_index × region × platform) 变体"""
    regions = regions or ["korea", "taiwan"]
    platforms = platforms or ["tiktok", "instagram"]

    total_combos = n * len(regions) * len(platforms)
    if total_combos > MAX_COMBO_LIMIT:
        raise ValueError(
            f"组合数过多（{total_combos} > {MAX_COMBO_LIMIT}）。"
            f"请减少 n（{n}）、地区数（{len(regions)}）或平台数（{len(platforms)}）。"
        )

    tasks = []
    for i in range(n):
        for region in regions:
            for platform in platforms:
                tasks.append(process_variant(
                    draft=draft,
                    variant_index=i,
                    region=region,
                    platform=platform,
                    duration=duration,
                    resolution=resolution,
                    user_override=user_override,
                ))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    return [r for r in results if isinstance(r, LocalizedScript)]
