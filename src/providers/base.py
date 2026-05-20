"""视频 Provider 抽象基类"""

import time
import asyncio
from abc import ABC, abstractmethod
from typing import Optional

from src.models import GenerationResult
from src.utils.error_handler import classify_error, get_strategy, calc_backoff, RetryLog
from config.settings import POLL_INTERVAL, MAX_POLL_ATTEMPTS, VIDEO_COST_ESTIMATE


class VideoProvider(ABC):
    """视频生成 Provider 抽象基类"""

    name: str = "base"
    cost_per_video: float = VIDEO_COST_ESTIMATE

    def __init__(self):
        self.gen_logs: list[dict] = []

    @abstractmethod
    async def submit_task(
        self,
        prompt: str,
        negative_prompt: str = "",
        seed: int = 42,
        aspect_ratio: str = "9:16",
        duration: int = 15,
        resolution: str = "1080p",
        reference_images: list = None,
        reference_videos: list = None,
        reference_audios: list = None,
        api_params: dict = None,
    ) -> str:
        """提交视频生成任务，返回 task_id"""
        pass

    @abstractmethod
    async def check_status(self, task_id: str) -> dict:
        """检查任务状态"""
        pass

    @abstractmethod
    async def download_video(self, video_url: str, output_path: str) -> str:
        """下载视频到本地"""
        pass

    async def _submit_with_retry(self, **kwargs) -> str:
        """提交任务，网络/限流错误自动重试"""
        last_exc = None
        for attempt in range(3):
            try:
                return await self.submit_task(**kwargs)
            except Exception as exc:
                last_exc = exc
                code = classify_error(exc)
                strategy = get_strategy(code)
                if not strategy.get("retry", False):
                    raise
                if attempt >= strategy.get("max_retries", 1):
                    raise
                backoff = calc_backoff(strategy, attempt + 1)
                self.gen_logs.append({
                    "action": "retry_submit", "error_code": code,
                    "attempt": attempt + 1, "backoff": backoff,
                })
                await asyncio.sleep(backoff)
        raise last_exc  # type: ignore[misc]

    async def _poll_once_with_retry(self, task_id: str) -> dict:
        """单次轮询，瞬态错误自动重试"""
        for retry in range(2):
            try:
                return await self.check_status(task_id)
            except Exception as exc:
                code = classify_error(exc)
                strategy = get_strategy(code)
                if not strategy.get("retry", False) or retry >= 1:
                    return {"state": "error", "error_code": code, "error_message": str(exc)}
                await asyncio.sleep(calc_backoff(strategy, retry + 1))
        return {"state": "unknown"}  # unreachable

    async def submit_and_wait(
        self,
        prompt: str = "",
        negative_prompt: str = "",
        seed: int = 42,
        aspect_ratio: str = "9:16",
        duration: int = 15,
        resolution: str = "1080p",
        reference_images: list = None,
        reference_videos: list = None,
        reference_audios: list = None,
        output_path: str = "",
        api_params: dict = None,
    ) -> GenerationResult:
        """提交任务 → 轮询 → 下载，含重试和耗时记录

        api_params: 翻译官输出的完整参数字典，优先使用其中的值。
        """

        t0 = time.monotonic()
        self.gen_logs = []

        # 1) 提交
        try:
            task_id = await self._submit_with_retry(
                prompt=prompt, negative_prompt=negative_prompt,
                seed=seed, aspect_ratio=aspect_ratio, duration=duration,
                resolution=resolution, reference_images=reference_images,
                reference_videos=reference_videos, reference_audios=reference_audios,
                api_params=api_params,
            )
        except Exception as exc:
            code = classify_error(exc)
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            self.gen_logs.append({"action": "submit_failed", "error_code": code, "duration_ms": elapsed_ms})
            return GenerationResult(
                status="failed", error_code=code,
                error_message=str(exc), duration_ms=elapsed_ms,
            )

        self.gen_logs.append({"action": "submitted", "task_id": task_id})

        # 2) 轮询
        for attempt in range(MAX_POLL_ATTEMPTS):
            status = await self._poll_once_with_retry(task_id)

            if status.get("state") == "completed":
                video_url = status.get("video_url", "")
                if video_url and output_path:
                    try:
                        file_path = await self.download_video(video_url, output_path)
                    except Exception as exc:
                        code = classify_error(exc)
                        elapsed_ms = int((time.monotonic() - t0) * 1000)
                        self.gen_logs.append({"action": "download_failed", "error_code": code, "duration_ms": elapsed_ms})
                        return GenerationResult(
                            status="failed", error_code=code,
                            error_message=f"下载失败: {exc}", duration_ms=elapsed_ms,
                        )
                    elapsed_ms = int((time.monotonic() - t0) * 1000)
                    self.gen_logs.append({"action": "completed", "duration_ms": elapsed_ms})
                    return GenerationResult(
                        status="completed", file_path=file_path,
                        video_url=video_url, duration_ms=elapsed_ms,
                        cost=self.cost_per_video,
                    )

                elapsed_ms = int((time.monotonic() - t0) * 1000)
                self.gen_logs.append({"action": "completed_no_download", "duration_ms": elapsed_ms})
                return GenerationResult(
                    status="completed", video_url=video_url,
                    duration_ms=elapsed_ms, cost=self.cost_per_video,
                )

            if status.get("state") in ("failed", "error"):
                code = status.get("error_code", "UNKNOWN")
                strategy = get_strategy(code)
                if strategy.get("retry", False) and attempt < strategy.get("max_retries", 0):
                    continue  # 让轮询继续尝试
                elapsed_ms = int((time.monotonic() - t0) * 1000)
                self.gen_logs.append({"action": "failed", "error_code": code, "duration_ms": elapsed_ms})
                return GenerationResult(
                    status="failed", error_code=code,
                    error_message=status.get("error_message", ""),
                    duration_ms=elapsed_ms, cost=0.0,
                )

            await asyncio.sleep(POLL_INTERVAL)

        # 超时
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        self.gen_logs.append({"action": "timeout", "duration_ms": elapsed_ms})
        return GenerationResult(
            status="failed", error_code="TIMEOUT",
            error_message=f"超时：等待 {MAX_POLL_ATTEMPTS * POLL_INTERVAL} 秒",
            duration_ms=elapsed_ms, cost=0.0,
        )


class VideoError(Exception):
    """视频生成错误"""
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f"[{code}] {message}")
