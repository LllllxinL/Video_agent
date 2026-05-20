"""Seedance 2.0 视频生成 Provider

第三方中转站 API（leonecloud）。
端点：POST /api/v2/open/aigc/seedance2-0
鉴权：Authorization: Bearer {AUTH_TOKEN}
"""

import os
import httpx
from typing import Optional

from src.providers.base import VideoProvider, VideoError
from src.models import GenerationResult
from config.settings import (
    SEEDANCE_API_KEY,
    SEEDANCE_BASE_URL,
    SEEDANCE_MODEL,
    VIDEO_COST_ESTIMATE,
)

# ── 状态映射（中转站 status → 内部 state）──
_STATUS_MAP = {
    "processing": "processing",
    "success":    "completed",
    "failed":     "failed",
}


# __SEEDANCE_V3_MARKER__ = True

class SeedanceProvider(VideoProvider):
    """Seedance 2.0 视频生成 Provider（leonecloud 中转站 + 文件上传）"""

    name = "seedance"
    cost_per_video = VIDEO_COST_ESTIMATE

    def __init__(self):
        super().__init__()
        self.api_key = SEEDANCE_API_KEY
        self.base_url = SEEDANCE_BASE_URL.rstrip("/")

        if not self.api_key or len(self.api_key) < 10:
            raise VideoError(
                "AUTH_CONFIG_ERROR",
                "Seedance API Key 未配置。请在 .env 中设置 SEEDANCE_API_KEY。"
            )

    # ═══ 公共接口 ═══════════════════════════════

    async def submit_task(
        self,
        prompt: str = "",
        negative_prompt: str = "",
        seed: int = 42,
        aspect_ratio: str = "9:16",
        duration: int = 5,
        resolution: str = "720p",
        reference_images: list = None,
        reference_videos: list = None,
        reference_audios: list = None,
        api_params: dict = None,
    ) -> str:
        """提交视频生成任务，返回 taskId。"""
        payload = await self._build_payload(
            prompt=prompt,
            negative_prompt=negative_prompt,
            seed=seed,
            aspect_ratio=aspect_ratio,
            duration=duration,
            resolution=resolution,
            reference_images=reference_images,
            reference_videos=reference_videos,
            reference_audios=reference_audios,
            api_params=api_params or {},
        )

        # 上传后等待中转站 CDN 同步
        import asyncio as _asyncio
        await _asyncio.sleep(2)

        headers = self._build_headers()
        url = f"{self.base_url}/api/v2/open/aigc/seedance2-0"

        for attempt in range(3):
            async with httpx.AsyncClient(timeout=120.0) as client:
                try:
                    resp = await client.post(url, headers=headers, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                except httpx.HTTPStatusError as exc:
                    body = exc.response.text if exc.response else ""
                    if attempt < 2:
                        import asyncio as _asyncio
                        await _asyncio.sleep(1.5 * (attempt + 1))
                        continue
                    raise VideoError("SUBMIT_FAILED", f"HTTP {exc.response.status_code}: {body[:300]}")
                except httpx.RequestError as exc:
                    if attempt < 2:
                        import asyncio as _asyncio
                        await _asyncio.sleep(1.5 * (attempt + 1))
                        continue
                    raise VideoError("NETWORK_ERROR", str(exc))

            code = data.get("code", -1)
            if code == 0:
                break
            if attempt < 2:
                import asyncio as _asyncio
                await _asyncio.sleep(1.5 * (attempt + 1))
        else:
            raise VideoError("SUBMIT_FAILED", f"重试3次后仍失败 (code={code}): {data.get('msg','')}")

        task_data = data.get("data", {})
        task_id = task_data.get("taskId", "")
        if not task_id:
            raise VideoError(
                "SUBMIT_FAILED",
                f"响应中未包含 taskId: {data}",
            )
        return task_id

    async def check_status(self, task_id: str) -> dict:
        """查询任务状态，返回统一格式的字典。"""
        headers = self._build_headers()
        url = f"{self.base_url}/api/v2/open/aigc/{task_id}"

        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                resp = await client.get(url, headers=headers)
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPError as exc:
                return {
                    "state": "failed",
                    "error_code": "POLL_FAILED",
                    "error_message": f"状态查询失败: {exc}",
                }

        code = data.get("code", -1)
        if code != 0:
            return {
                "state": "failed",
                "error_code": f"API_ERROR_{code}",
                "error_message": data.get("msg", ""),
            }

        task_data = data.get("data", {})
        raw_status = task_data.get("status", "processing")
        state = _STATUS_MAP.get(raw_status, "processing")

        result = {
            "state": state,
            "video_url": "",
            "error_code": "",
            "error_message": "",
        }

        if state == "completed":
            # 优先从 result 数组取
            video_list = task_data.get("result", [])
            if video_list and len(video_list) > 0:
                result["video_url"] = video_list[0]
            # fallback: 从 output.content.video_url 取
            if not result["video_url"]:
                output = task_data.get("output", {})
                content = output.get("content", {})
                if isinstance(content, dict):
                    result["video_url"] = content.get("video_url", "")

        elif state == "failed":
            error_msg = task_data.get("errorMsg", "")
            output = task_data.get("output", {})
            error = output.get("error", {})
            if isinstance(error, dict):
                result["error_code"] = error.get("code", "UNKNOWN")
                result["error_message"] = error.get("message", error_msg)
            else:
                result["error_message"] = error_msg or "未知错误"

        return result

    async def download_video(self, video_url: str, output_path: str) -> str:
        """下载视频到本地。"""
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        async with httpx.AsyncClient(timeout=120.0) as client:
            try:
                resp = await client.get(video_url)
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                raise VideoError("DOWNLOAD_FAILED", f"下载失败: {exc}")

            with open(output_path, "wb") as f:
                f.write(resp.content)

        return output_path

    # ═══ 内部方法 ═══════════════════════════════

    def _build_headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def _build_payload(
        self,
        prompt: str,
        negative_prompt: str,
        seed: int,
        aspect_ratio: str,
        duration: int,
        resolution: str,
        reference_images: Optional[list],
        reference_videos: Optional[list],
        reference_audios: Optional[list],
        api_params: dict,
    ) -> dict:
        """组装 API 请求体（camelCase 参数名）。"""
        # api_params 优先，回退到独立参数
        model = api_params.get("model", SEEDANCE_MODEL)
        ratio = api_params.get("ratio", api_params.get("aspect_ratio", aspect_ratio))
        dur = api_params.get("duration", duration)
        res = api_params.get("resolution", resolution)
        generate_audio = api_params.get("generate_audio", False)
        watermark = api_params.get("watermark", False)
        camera_fixed = api_params.get("camera_fixed", False)
        return_last_frame = api_params.get("return_last_frame", False)
        callback_url = api_params.get("callback_url", "")
        task_seed = api_params.get("seed", seed)

        # content 数组：text + 图片/视频/音频 URL（本地路径走 OSS 上传）
        content: list[dict] = [{"type": "text", "text": prompt}]

        # 统一处理所有多模态素材：去重 + 上传 OSS + 按类型分配 role
        media_items: list[tuple[str, str]] = []  # [(path, kind), ...]
        if reference_images:
            for p in reference_images:
                media_items.append((p, "image"))
        if reference_videos:
            for p in reference_videos:
                media_items.append((p, "video"))
        if reference_audios:
            for p in reference_audios:
                media_items.append((p, "audio"))

        # 去重 + 中转站上传
        if media_items:
            from src.utils.file_uploader import ensure_urls
            paths = [p for p, _ in media_items]
            urls = await ensure_urls(paths)
            for (_, kind), url in zip(media_items, urls):
                if not url:  # 上传失败的跳过
                    continue
                if kind == "image":
                    content.append({
                        "type": "image_url",
                        "image_url": {"url": url},
                        "role": "reference_image",
                    })
                elif kind == "video":
                    content.append({
                        "type": "video_url",
                        "video_url": {"url": url},
                        "role": "reference_video",
                    })
                elif kind == "audio":
                    content.append({
                        "type": "audio_url",
                        "audio_url": {"url": url},
                        "role": "reference_audio",
                    })

        payload: dict = {
            "model": model,
            "content": content,
            "ratio": ratio,
            "duration": dur,
            "resolution": res,
        }

        # 可选参数（camelCase）
        if generate_audio:
            payload["generateAudio"] = True
        if watermark:
            payload["watermark"] = True
        if camera_fixed:
            payload["cameraFixed"] = True
        if return_last_frame:
            payload["returnLastFrame"] = True
        if callback_url:
            payload["callbackUrl"] = callback_url
        if task_seed and task_seed != 42:
            payload["seed"] = task_seed
        if negative_prompt:
            payload["negative_prompt"] = negative_prompt

        return payload
