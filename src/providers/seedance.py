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


class SeedanceProvider(VideoProvider):
    """Seedance 2.0 视频生成 Provider（leonecloud 中转站）"""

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
            api_params=api_params or {},
        )

        headers = self._build_headers()
        url = f"{self.base_url}/api/v2/open/aigc/seedance2-0"

        async with httpx.AsyncClient(timeout=60.0) as client:
            try:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPStatusError as exc:
                body = exc.response.text if exc.response else ""
                raise VideoError(
                    "SUBMIT_FAILED",
                    f"提交任务失败 (HTTP {exc.response.status_code}): {body[:500]}",
                )
            except httpx.RequestError as exc:
                raise VideoError("NETWORK_ERROR", f"网络错误: {exc}")

        # 响应格式：{"code": 0, "msg": "success", "data": {"taskId": "...", ...}}
        code = data.get("code", -1)
        if code != 0:
            # 调试：保存失败 payload 供对比
            import json as _json, time as _time
            _debug = dict(payload)
            if "content" in _debug:
                _debug["content"] = [{"type": c.get("type"), "url_len": len(str(c.get("image_url", {}).get("url", "")))} if c.get("type") != "text" else c for c in _debug["content"]]
            _debug_path = f"/Users/aa00083/Desktop/流量池搭建项目/video-agent/output/_debug_payload_{int(_time.time())}.json"
            with open(_debug_path, "w") as _f:
                _json.dump(_debug, _f, ensure_ascii=False, indent=2)
            raise VideoError(
                "SUBMIT_FAILED",
                f"API 返回错误 (code={code}): {data.get('msg', '')} "
                f"[payload={len(str(payload))}字节] 已保存调试文件: {_debug_path}",
            )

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

    def _build_payload(
        self,
        prompt: str,
        negative_prompt: str,
        seed: int,
        aspect_ratio: str,
        duration: int,
        resolution: str,
        reference_images: Optional[list],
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

        # content 数组：text + 可选 image_url（本地路径自动转 base64，最多1张）
        content: list[dict] = [{"type": "text", "text": prompt}]
        if reference_images:
            import base64 as _b64
            for img_path in reference_images[:1]:  # 只取第一张
                img_url = img_path
                if not img_path.startswith(("http://", "https://", "data:")):
                    try:
                        from PIL import Image as _PILImage
                        import io as _io
                        img = _PILImage.open(img_path)
                        img.thumbnail((768, 768), _PILImage.LANCZOS)
                        buf = _io.BytesIO()
                        img.convert("RGB").save(buf, format="JPEG", quality=60)
                        b64 = _b64.b64encode(buf.getvalue()).decode("utf-8")
                        img_url = f"data:image/jpeg;base64,{b64}"
                    except Exception:
                        continue
                content.append({
                    "type": "image_url",
                    "image_url": {"url": img_url},
                    "role": "reference_image",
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
