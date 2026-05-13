"""后处理：字幕压制"""

import os
import subprocess
from pathlib import Path


async def add_subtitles(video_path: str, subtitle_text: str, output_path: str) -> str:
    """为视频添加字幕"""

    # 1. 生成 SRT 字幕文件
    srt_path = video_path.replace(".mp4", ".srt")
    _create_srt(subtitle_text, srt_path, duration=15)

    # 2. 用 ffmpeg 合成字幕
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    # 检查字幕文件是否存在
    if not os.path.exists(srt_path):
        # 如果 SRT 生成失败，直接复制原视频
        import shutil
        shutil.copy2(video_path, output_path)
        return output_path

    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-vf", f"subtitles={srt_path}:force_style='FontSize=24,PrimaryColour=&HFFFFFF,OutlineColour=&H000000,Outline=2'",
        "-c:a", "copy",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        output_path
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if result.returncode == 0 and os.path.exists(output_path):
            return output_path
        else:
            # 字幕合成失败，返回原视频
            import shutil
            shutil.copy2(video_path, output_path)
            return output_path
    except Exception:
        import shutil
        shutil.copy2(video_path, output_path)
        return output_path


def _create_srt(text: str, output_path: str, duration: int = 15):
    """创建 SRT 字幕文件"""

    # 按字符数分句：每行最多 15 个字符（适合中文，避免空格分句 bug）
    max_chars = 15
    lines = []
    for i in range(0, len(text), max_chars):
        chunk = text[i:i + max_chars].strip()
        if chunk:
            lines.append(chunk)

    if not lines:
        lines = [text[:50] if text else "字幕"]

    # 每行分配的时间
    line_duration = duration / max(len(lines), 1)

    with open(output_path, "w", encoding="utf-8") as f:
        for i, line in enumerate(lines):
            start_sec = i * line_duration
            end_sec = min((i + 1) * line_duration, duration)

            start_time = _format_time(start_sec)
            end_time = _format_time(end_sec)

            f.write(f"{i + 1}\n")
            f.write(f"{start_time} --> {end_time}\n")
            f.write(f"{line}\n\n")


def _format_time(seconds: float) -> str:
    """格式化时间为 SRT 格式"""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds % 1) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"
