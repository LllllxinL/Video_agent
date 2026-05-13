"""Mock Provider：用于测试阶段"""

import os
import shutil
import asyncio
from pathlib import Path
from src.providers.base import VideoProvider


class MockProvider(VideoProvider):
    """Mock 视频生成 Provider"""

    name = "mock"
    cost_per_video = 0.0

    def __init__(self):
        super().__init__()
        self.demo_dir = Path(__file__).parent.parent.parent / "assets" / "demo_videos"
        self.demo_videos = []
        if self.demo_dir.exists():
            self.demo_videos = list(self.demo_dir.glob("*.mp4"))

    async def submit_task(self, **kwargs) -> str:
        """模拟提交任务"""
        import uuid
        return f"mock_task_{uuid.uuid4().hex[:8]}"

    async def check_status(self, task_id: str) -> dict:
        """模拟检查状态（延迟2秒后返回完成）"""
        await asyncio.sleep(2)
        return {"state": "completed", "video_url": f"mock://{task_id}"}

    async def download_video(self, video_url: str, output_path: str) -> str:
        """复制 demo 视频到输出路径"""
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        if self.demo_videos:
            # 随机选择一个 demo 视频
            import random
            source = random.choice(self.demo_videos)
            shutil.copy2(source, output_path)
        else:
            # 如果没有 demo 视频，用 ffmpeg 生成占位视频
            await self._generate_placeholder(output_path)

        return output_path

    async def _generate_placeholder(self, output_path: str):
        """用 ffmpeg 生成占位视频"""
        import subprocess
        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i", "color=c=darkblue:s=1080x1920:d=5",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            output_path
        ]
        subprocess.run(cmd, capture_output=True, check=False)
