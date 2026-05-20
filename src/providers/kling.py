"""Kling 3.0 视频生成 Provider（leonecloud 中转站）

端点：POST /api/v2/open/aigc/kling-3.0
鉴权：Authorization: Bearer {AUTH_TOKEN}
Base URL: https://mm-internal-cn.leonecloud.com

与 Seedance 共享同一个中转站，文件上传逻辑可直接复用。
"""

import os
import httpx
from typing import Optional

from src.providers.base import VideoProvider, VideoError
from src.models import GenerationResult
from config.settings import (
    KLING_API_KEY,
    SEEDANCE_API_KEY,
    SEEDANCE_BASE_URL,
    VIDEO_COST_ESTIMATE,
)

# ── 状态映射（中转站 status → 内部 state）──
_STATUS_MAP = {
    "processing": "processing",
    "success":    "completed",
    "failed":     "failed",
}

# ── 分辨率映射（Seedance → Kling）──
_RESOLUTION_MAP = {
    "480p": "std",
    "720p": "std",
    "1080p": "pro",
}

# ── 宽高比映射（Seedance → Kling，不支持的回退 9:16）──
_RATIO_MAP = {
    "16:9": "16:9",
    "9:16": "9:16",
    "1:1":  "1:1",
    "4:3":  "9:16",
    "3:4":  "9:16",
    "21:9": "16:9",
}


class KlingProvider(VideoProvider):
    """Kling 3.0 视频生成 Provider（leonecloud 中转站）"""

    name = "kling"
    cost_per_video = VIDEO_COST_ESTIMATE

    def __init__(self):
        super().__init__()
        # Kling 与 Seedance 共享中转站，默认回退到 SEEDANCE 配置
        self.api_key = (KLING_API_KEY or SEEDANCE_API_KEY or "").strip()
        self.base_url = (SEEDANCE_BASE_URL or "https://mm-internal-cn.leonecloud.com").rstrip("/")

        if not self.api_key or len(self.api_key) < 10:
            raise VideoError(
                "AUTH_CONFIG_ERROR",
                "Kling API Key 未配置。请在 .env 中设置 KLING_API_KEY 或 SEEDANCE_API_KEY。"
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
        payload = self._build_payload(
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

        headers = self._build_headers()
        url = f"{self.base_url}/api/v2/open/aigc/kling-3.0"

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
            if code == 40001:
                # 余额不足，不重试
                raise VideoError("INSUFFICIENT_BALANCE", data.get("msg", "余额不足"))
            if attempt < 2:
                import asyncio as _asyncio
                await _asyncio.sleep(1.5 * (attempt + 1))
        else:
            raise VideoError("SUBMIT_FAILED", f"重试3次后仍失败 (code={code}): {data.get('msg','')}")

        task_data = data.get("data", {})
        task_id = task_data.get("taskId", "")
        if not task_id:
            raise VideoError("SUBMIT_FAILED", f"响应中未包含 taskId: {data}")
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
            video_list = task_data.get("result", [])
            if video_list and len(video_list) > 0:
                result["video_url"] = video_list[0]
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

    def _build_payload(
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
        """组装 Kling API 请求体。"""
        # api_params 优先
        mode = api_params.get("mode", _RESOLUTION_MAP.get(resolution, "pro"))
        ratio = api_params.get("aspectRatio", _RATIO_MAP.get(aspect_ratio, "9:16"))
        dur = api_params.get("duration", duration)
        sound = api_params.get("sound", False)
        gen_type = api_params.get("genType", "t2v")
        multi_shots = api_params.get("multiShots", False)
        multi_prompt = api_params.get("multiPrompt", None)
        kling_elements = api_params.get("klingElements", None)
        callback_url = api_params.get("callbackUrl", "")

        payload: dict = {
            "prompt": prompt,
            "genType": gen_type,
            "mode": mode,
            "duration": dur,
            "aspectRatio": ratio,
            "sound": bool(sound),
        }

        # 图片参考
        if reference_images:
            urls = [p for p in reference_images if p.startswith(("http://", "https://"))]
            if urls:
                payload["genType"] = "i2v"
                payload["imageUrls"] = urls[:2]  # Kling 最多 2 张（首帧+尾帧）

        # 多镜头
        if multi_shots and multi_prompt:
            payload["multiShots"] = True
            payload["multiPrompt"] = multi_prompt
            # 多镜头时 prompt 可省略
            if "prompt" in payload and not payload["prompt"]:
                del payload["prompt"]

        # 元素引用
        if kling_elements:
            payload["klingElements"] = kling_elements

        # 回调
        if callback_url:
            payload["callbackUrl"] = callback_url

        return payload
