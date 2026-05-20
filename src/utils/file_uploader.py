"""中转站文件上传工具

通过中转站 multipart/form-data 接口上传文件，获取公网 URL。
支持图片/视频/音频，单文件最大 100MB。

视频文件上传前会做 r2v 预检：Seedance 要求参考视频
  - 像素数 >= 409600（约 640×640）
  - 时长 >= 1.8 秒
任一不达标时用 ffmpeg 等比放大 + setpts 慢放，输出 mp4 临时文件后再上传。
"""

import os
import shutil
import subprocess
import sys
import tempfile
from typing import Optional

import httpx
from config.settings import SEEDANCE_API_KEY, SEEDANCE_BASE_URL

_cache: dict[str, str] = {}

VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
SEEDANCE_R2V_MIN_PIXELS = 409600  # 来自中转站错误信息
SEEDANCE_R2V_MIN_DURATION = 1.8   # 来自中转站错误信息（秒）


def _probe_video(path: str) -> Optional[tuple[int, int, float]]:
    """用 ffprobe 取视频 (width, height, duration_seconds)；失败返回 None。"""
    try:
        out = subprocess.check_output([
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height:format=duration",
            "-of", "default=nw=1:nk=1",
            path,
        ], stderr=subprocess.STDOUT, timeout=15).decode().strip().splitlines()
        # 输出 3 行：width / height / duration
        w = int(out[0])
        h = int(out[1])
        dur = float(out[2])
        return w, h, dur
    except Exception as e:
        print(f"[file_uploader] ffprobe 失败 {path}: {e}", file=sys.stderr)
        return None


def _transcode_video(src: str, dst: str, src_w: int, src_h: int, src_dur: float) -> bool:
    """ffmpeg 一次处理：等比放大到 >= 409600 像素 + setpts 慢放到 >= 1.8s。"""
    import math
    # 分辨率缩放（满足则不变）
    if src_w * src_h < SEEDANCE_R2V_MIN_PIXELS:
        scale = math.sqrt(SEEDANCE_R2V_MIN_PIXELS / (src_w * src_h)) * 1.02
        new_w = int(math.ceil(src_w * scale))
        new_h = int(math.ceil(src_h * scale))
        new_w += new_w % 2
        new_h += new_h % 2
    else:
        new_w, new_h = src_w, src_h

    # 时长慢放（满足则不变）。setpts 的倍率 = 目标时长 / 当前时长
    if src_dur < SEEDANCE_R2V_MIN_DURATION:
        target_dur = SEEDANCE_R2V_MIN_DURATION + 0.2  # 留余量到 2.0s
        pts_mult = target_dur / src_dur
        vf = f"scale={new_w}:{new_h},setpts={pts_mult:.4f}*PTS"
    else:
        vf = f"scale={new_w}:{new_h}"

    try:
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", src,
            "-vf", vf,
            "-an",  # 丢音轨（setpts 与 atempo 配对复杂，参考视频用不上音频）
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p",
            dst,
        ], check=True, timeout=120)
        print(
            f"[file_uploader] 视频预处理 {src_w}x{src_h}@{src_dur:.2f}s "
            f"→ {new_w}x{new_h}@>={SEEDANCE_R2V_MIN_DURATION}s",
            file=sys.stderr,
        )
        return True
    except Exception as e:
        print(f"[file_uploader] ffmpeg 预处理失败 {src}: {e}", file=sys.stderr)
        return False


def _ensure_video_constraints(path: str) -> str:
    """视频文件做 r2v 预检（分辨率 + 时长）；不达标返回处理后的临时文件路径。
    达标或处理失败时返回原路径。"""
    ext = os.path.splitext(path)[1].lower()
    if ext not in VIDEO_EXTS:
        return path
    probe = _probe_video(path)
    if not probe:
        return path
    w, h, dur = probe
    if w * h >= SEEDANCE_R2V_MIN_PIXELS and dur >= SEEDANCE_R2V_MIN_DURATION:
        return path
    tmp_dir = tempfile.mkdtemp(prefix="seedance_r2v_")
    # 慢放后强制输出 mp4，避免某些容器（如 mov）和 setpts 配合时出问题
    dst = os.path.join(tmp_dir, os.path.splitext(os.path.basename(path))[0] + ".mp4")
    if _transcode_video(path, dst, w, h, dur):
        return dst
    return path


async def upload_to_transit(local_path: str) -> str:
    """上传单个文件到中转站，返回公网 URL。已上传过的路径走缓存。"""
    if local_path.startswith(("http://", "https://")):
        return local_path
    if local_path in _cache:
        return _cache[local_path]

    upload_path = _ensure_video_constraints(local_path)

    url = f"{SEEDANCE_BASE_URL}/api/v2/open/upload"
    headers = {"Authorization": f"Bearer {SEEDANCE_API_KEY}"}
    filename = os.path.basename(upload_path)

    async with httpx.AsyncClient(timeout=120.0) as client:
        with open(upload_path, "rb") as f:
            files = {"file": (filename, f, "application/octet-stream")}
            resp = await client.post(url, headers=headers, files=files)
            resp.raise_for_status()
            data = resp.json()

    # 清理临时放大文件
    if upload_path != local_path:
        try:
            shutil.rmtree(os.path.dirname(upload_path), ignore_errors=True)
        except Exception:
            pass

    code = data.get("code", -1)
    if code != 0:
        raise RuntimeError(f"中转站上传失败 (code={code}): {data.get('msg', '')}")

    file_url = data["data"]["url"]
    _cache[local_path] = file_url
    return file_url


async def ensure_urls(paths: Optional[list[str]]) -> list[str]:
    """批量上传，单文件失败不中断整体，失败返回空字符串。"""
    if not paths:
        return []
    result = []
    for p in paths:
        try:
            result.append(await upload_to_transit(p))
        except Exception as e:
            print(f"[file_uploader] 上传失败 {p}: {e}", file=sys.stderr)
            result.append("")
    return result
