"""ScriptAgent：脚本生成的独立入口

把脚本生成管线从 Streamlit 应用里剥出来，封装成一个
不依赖任何 UI 框架的纯 Python 类。Hermes / FastAPI / CLI / 飞书 bot
都直接调这一个类。

典型用法：

    from src.agent import ScriptAgent

    agent = ScriptAgent()
    result = await agent.generate(
        text="韩国美妆博主推荐保湿面霜，要有使用前后对比",
        regions=["korea", "taiwan"],
        platforms=["tiktok", "instagram"],
        duration=9,
    )
    print(result["variants"][0]["seedance_prompt"])
"""

import time
from typing import Awaitable, Callable, Optional

from src.models import CreativeInput, LocalizedScript, ScriptDraft, StructuredInfo
from src.nodes.creative_parser import parse_creative_input
from src.nodes.experts import generate_all_variants
from src.nodes.script_generator import generate_script_draft

# 进度回调类型：(step_name, payload) → None | Awaitable[None]
ProgressCb = Callable[[str, dict], Optional[Awaitable[None]]]


class ScriptAgent:
    """视频脚本生成 Agent

    输入：文字创意 + 参数
    输出：结构化结果 dict（含母版 + 多个本地化变体）

    无任何 UI 依赖，纯异步。
    """

    DEFAULT_REGIONS = ["korea", "taiwan"]
    DEFAULT_PLATFORMS = ["tiktok", "instagram"]

    async def generate(
        self,
        text: str,
        regions: Optional[list[str]] = None,
        platforms: Optional[list[str]] = None,
        duration: int = 9,
        num_shots: Optional[int] = None,
        resolution: str = "720p",
        reference_images: Optional[list[str]] = None,
        reference_videos: Optional[list[str]] = None,
        reference_audios: Optional[list[str]] = None,
        user_override: Optional[dict] = None,
        progress: Optional[ProgressCb] = None,
    ) -> dict:
        """生成视频脚本（支持多变体）。

        Args:
            text: 用户的一句话创意描述
            regions: 地区列表，默认 ["korea", "taiwan"]
            platforms: 平台列表，默认 ["tiktok", "instagram"]
            duration: 视频时长（秒），4-15
            num_shots: 分镜数；None 表示让系统按时长自动判断
            resolution: 分辨率，"480p" / "720p" / "1080p"
            reference_images: 参考图片本地路径列表（最多 9 张）
            reference_videos: 参考视频本地路径列表
            reference_audios: 参考音频本地路径列表
            user_override: 透传到 api_params 的覆盖参数（如 generate_audio=True）
            progress: 可选进度回调，签名 (step: str, payload: dict) → 同步或异步

        Returns:
            dict：
              {
                "ok": True,
                "structured_info": {...},
                "draft": {"content": "...", "seedance_prompt": "..."},
                "variants": [
                  {
                    "region": "korea",
                    "platform": "tiktok",
                    "content": "...",
                    "seedance_prompt": "...",
                    "style_tags": [...],
                    "api_params": {...},
                    "reference_images": [...],
                    "reference_videos": [...],
                    "reference_audios": [...],
                  },
                  ...
                ],
                "elapsed_ms": 12345,
              }
        """
        t0 = time.monotonic()
        regions = regions or self.DEFAULT_REGIONS
        platforms = platforms or self.DEFAULT_PLATFORMS

        # ── Step 1: 解析创意 ──
        await _emit(progress, "parsing", {"text": text})
        structured_info = await parse_creative_input(CreativeInput(
            mode="minimal",
            text=text,
            reference_images=reference_images or [],
            reference_videos=reference_videos or [],
            reference_audios=reference_audios or [],
        ))

        # ── Step 2: 生成母版脚本 ──
        await _emit(progress, "drafting", {
            "subject": structured_info.subject,
            "theme": structured_info.theme,
        })
        draft = await generate_script_draft(
            structured_info,
            duration=duration,
            num_shots=num_shots,
        )

        # ── Step 3: 本地化所有变体 ──
        await _emit(progress, "localizing", {
            "combos": len(regions) * len(platforms),
        })
        scripts = await generate_all_variants(
            draft=draft,
            n=1,
            regions=regions,
            platforms=platforms,
            duration=duration,
            resolution=resolution,
            user_override=user_override,
        )

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        await _emit(progress, "done", {"elapsed_ms": elapsed_ms, "count": len(scripts)})

        return {
            "ok": True,
            "elapsed_ms": elapsed_ms,
            "structured_info": _structured_info_to_dict(structured_info),
            "draft": {
                "content": draft.content,
                "seedance_prompt": draft.seedance_prompt,
            },
            "variants": [_variant_to_dict(s) for s in scripts],
        }

    async def generate_one(
        self,
        text: str,
        region: str = "korea",
        platform: str = "tiktok",
        duration: int = 9,
        num_shots: Optional[int] = None,
        resolution: str = "720p",
        reference_images: Optional[list[str]] = None,
        reference_videos: Optional[list[str]] = None,
        reference_audios: Optional[list[str]] = None,
        user_override: Optional[dict] = None,
        progress: Optional[ProgressCb] = None,
    ) -> dict:
        """单变体快捷方法（适合聊天场景，一次只生成一个脚本）。

        返回值与 generate() 一致，但 variants 数组只有 1 个元素。
        """
        return await self.generate(
            text=text,
            regions=[region],
            platforms=[platform],
            duration=duration,
            num_shots=num_shots,
            resolution=resolution,
            reference_images=reference_images,
            reference_videos=reference_videos,
            reference_audios=reference_audios,
            user_override=user_override,
            progress=progress,
        )


async def _emit(cb: Optional[ProgressCb], step: str, payload: dict) -> None:
    """调用进度回调，兼容同步/异步函数。"""
    if cb is None:
        return
    rv = cb(step, payload)
    if hasattr(rv, "__await__"):
        await rv


def _structured_info_to_dict(info: StructuredInfo) -> dict:
    """StructuredInfo → 轻量 dict（剥掉 Pydantic 元数据）"""
    return {
        "subject": info.subject,
        "theme": info.theme,
        "mood": info.mood,
        "audience": info.audience,
        "key_elements": list(info.key_elements),
        "product_name": info.product_name,
        "selling_points": info.selling_points,
    }


def _variant_to_dict(s: LocalizedScript) -> dict:
    """LocalizedScript → 轻量 dict"""
    return {
        "region": s.region,
        "platform": s.platform,
        "variant_index": s.variant_index,
        "content": s.content,
        "seedance_prompt": s.seedance_prompt,
        "style_tags": list(s.style_tags),
        "api_params": dict(s.api_params),
        "reference_images": list(s.reference_images),
        "reference_videos": list(s.reference_videos),
        "reference_audios": list(s.reference_audios),
    }
