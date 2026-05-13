"""可灵 Provider"""

import httpx
import asyncio
import os
from pathlib import Path
from src.providers.base import VideoProvider, VideoError
from src.models import GenerationResult
from config.settings import KLING_API_KEY, KLING_API_SECRET


class KlingProvider(VideoProvider):
    """可灵视频生成 Provider"""

    name = "kling"

    def __init__(self):
        super().__init__()
        self.api_key = KLING_API_KEY
        self.api_secret = KLING_API_SECRET
        self.base_url = "https://api.klingai.com"

    async def submit_task(self, **kwargs) -> str:
        """提交视频生成任务"""
        if not self.api_key:
            raise VideoError("CONFIG_ERROR", "可灵 API Key 未配置")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        payload = {
            "prompt": kwargs.get("prompt", ""),
            "negative_prompt": kwargs.get("negative_prompt", ""),
            "duration": kwargs.get("duration", 5),
            "aspect_ratio": kwargs.get("aspect_ratio", "9:16"),
        }

        # 可灵实际 API 需要根据其文档调整
        # 这里是预留接口结构
        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                resp = await client.post(
                    f"{self.base_url}/v1/videos",
                    headers=headers,
                    json=payload
                )
                resp.raise_for_status()
                data = resp.json()
                return data.get("task_id", data.get("id", ""))
            except httpx.HTTPError as e:
                raise VideoError("SUBMIT_FAILED", f"提交任务失败: {str(e)}")

    async def check_status(self, task_id: str) -> dict:
        """检查任务状态"""
        headers = {"Authorization": f"Bearer {self.api_key}"}

        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                resp = await client.get(
                    f"{self.base_url}/v1/videos/{task_id}",
                    headers=headers
                )
                resp.raise_for_status()
                data = resp.json()

                # 映射可灵状态到统一格式
                status_map = {
                    "pending": "pending",
                    "processing": "processing",
                    "succeeded": "completed",
                    "failed": "failed",
                }

                return {
                    "state": status_map.get(data.get("status", ""), "processing"),
                    "video_url": data.get("video_url", ""),
                    "error_code": data.get("error_code", ""),
                    "error_message": data.get("error_message", "")
                }
            except httpx.HTTPError as e:
                return {"state": "failed", "error_message": str(e)}

    async def download_video(self, video_url: str, output_path: str) -> str:
        """下载视频"""
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.get(video_url)
            resp.raise_for_status()

            with open(output_path, "wb") as f:
                f.write(resp.content)

        return output_path
