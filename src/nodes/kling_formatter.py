"""Kling 3.0 Prompt 适配器

将 Seedance 风格的 seedance_prompt（标签式时间轴）转换为 Kling 3.0 可消费的格式。

转换策略：
- 单镜模式（无时间轴标记）：直接把 seedance_prompt 作为 Kling prompt
- 多镜模式（有时间轴标记）：提取每个分镜的"画面""动作""光影/镜头""细节"，
  转成 Kling multiPrompt 数组
- 图片/视频参考：复用已有的公网 URL（file_uploader 已处理上传）
- 全局元信息（[风格][场景][人物/主体]）融入每段 prompt 保证连贯性
"""

import re
from typing import Optional


# ── 分辨率映射 ──
_RESOLUTION_MAP = {
    "480p": "std",
    "720p": "std",
    "1080p": "pro",
}

# ── 宽高比映射（不支持的回退 9:16）──
_RATIO_MAP = {
    "16:9": "16:9",
    "9:16": "9:16",
    "1:1": "1:1",
    "4:3": "9:16",
    "3:4": "9:16",
    "21:9": "16:9",
}


def _extract_global_meta(prompt: str) -> str:
    """提取 [风格][场景][人物/主体] 等全局元信息，返回紧凑的自然语言。"""
    meta_parts = []
    for tag in ("[风格]", "[场景]", "[人物/主体]", "[主体]"):
        pattern = re.compile(re.escape(tag) + r"\s*(.*?)(?=\n\[|\n\n|\Z)", re.DOTALL)
        m = pattern.search(prompt)
        if m:
            text = m.group(1).strip().replace("\n", " ")
            if text:
                meta_parts.append(text)
    return "，".join(meta_parts)


def _extract_shots(prompt: str) -> list[dict]:
    """从标签式时间轴提取分镜列表。"""
    shots = []
    # 匹配 [00:00-00:05] 镜头1：主题
    # 捕获到下一个 [00:xx-...] 或 [约束] 为止
    pattern = re.compile(
        r"\[(\d{2}:\d{2})-(\d{2}:\d{2})\]\s*[^\n]*\n(.*?)(?=\n?\[\d{2}:\d{2}-\d{2}:\d{2}\]|\[约束\]|\Z)",
        re.DOTALL,
    )
    for m in pattern.finditer(prompt):
        start, end, block = m.group(1), m.group(2), m.group(3)
        # 提取各字段
        lines = block.strip().splitlines()
        shot_text = ""
        for line in lines:
            for prefix in ("画面：", "动作：", "光影/镜头：", "镜头：", "细节：", "景别："):
                if line.startswith(prefix):
                    shot_text += line[len(prefix):].strip() + "，"
                    break
        shot_text = shot_text.rstrip("，")
        # 计算时长
        s = int(start.split(":")[0]) * 60 + int(start.split(":")[1])
        e = int(end.split(":")[0]) * 60 + int(end.split(":")[1])
        duration = max(e - s, 1)
        if shot_text:
            shots.append({"prompt": shot_text, "duration": duration})
    return shots


def convert_seedance_to_kling(
    seedance_prompt: str,
    duration: int = 5,
    aspect_ratio: str = "9:16",
    resolution: str = "720p",
    sound: bool = False,
    reference_images: Optional[list] = None,
    api_params: Optional[dict] = None,
) -> dict:
    """将 seedance_prompt 转换为 Kling 3.0 API 参数。

    返回 dict，字段与 Kling API 对应：
    {
        "prompt": str,          # 单镜 prompt（多镜时省略）
        "genType": "t2v"/"i2v",
        "mode": "std"/"pro"/"4K",
        "duration": int,
        "aspectRatio": str,
        "sound": bool,
        "multiShots": bool,     # 多镜时 True
        "multiPrompt": [...],   # 多镜时填充
        "imageUrls": [...],     # 有图片参考时填充
    }
    """
    params = api_params or {}

    # 基础参数
    result: dict = {
        "genType": "t2v",
        "mode": params.get("mode", _RESOLUTION_MAP.get(resolution, "pro")),
        "duration": params.get("duration", duration),
        "aspectRatio": params.get("aspectRatio", _RATIO_MAP.get(aspect_ratio, "9:16")),
        "sound": params.get("sound", sound),
    }

    # 图片参考
    if reference_images:
        urls = [p for p in reference_images if p.startswith(("http://", "https://"))]
        if urls:
            result["genType"] = "i2v"
            result["imageUrls"] = urls[:2]

    # 判断是否多镜
    if re.search(r"\[\d{2}:\d{2}-\d{2}:\d{2}\]", seedance_prompt):
        shots = _extract_shots(seedance_prompt)
        meta = _extract_global_meta(seedance_prompt)
        if shots:
            result["multiShots"] = True
            result["multiPrompt"] = []
            for shot in shots:
                prompt_text = shot["prompt"]
                if meta:
                    # 把全局风格融入每段，避免断片
                    prompt_text = f"{meta}。{prompt_text}"
                # Kling 限制：单段 prompt 最多 500 字符
                if len(prompt_text) > 500:
                    prompt_text = prompt_text[:497] + "..."
                result["multiPrompt"].append({
                    "prompt": prompt_text,
                    "duration": shot["duration"],
                })
            # 多镜头时总 duration = 各段之和（如果超过限制则截断）
            total = sum(s["duration"] for s in shots)
            if total <= 15:
                result["duration"] = total
            else:
                result["duration"] = 15
            return result

    # 单镜：直接作为 prompt
    # 去掉标签结构，保留纯描述文本
    clean_prompt = seedance_prompt
    # 去掉 [风格] [场景] 等标签前缀，但保留内容
    clean_prompt = re.sub(r"\[(风格|场景|人物/主体|主体|约束)\]\s*", "", clean_prompt)
    # 去掉时间轴标记行
    clean_prompt = re.sub(r"\[\d{2}:\d{2}-\d{2}:\d{2}\][^\n]*\n", "", clean_prompt)
    # 去掉字段前缀
    for prefix in ("画面：", "动作：", "光影/镜头：", "镜头：", "细节：", "景别："):
        clean_prompt = clean_prompt.replace(prefix, "")
    # 清理多余空行
    clean_prompt = " ".join(line.strip() for line in clean_prompt.splitlines() if line.strip())
    # 截断到 Kling 限制（500字符）
    if len(clean_prompt) > 500:
        clean_prompt = clean_prompt[:497] + "..."

    result["prompt"] = clean_prompt
    return result


class KlingPromptFormatter:
    """Kling 3.0 Prompt 格式化器（从 LocalizedScript / ScriptDraft 适配）"""

    def __init__(
        self,
        resolution: str = "720p",
        sound: bool = False,
    ):
        self.resolution = resolution
        self.sound = sound

    def format(
        self,
        script,
        fixed_duration: Optional[int] = None,
    ) -> dict:
        """接收 ScriptDraft / LocalizedScript，返回 Kling API 参数字典。

        返回格式：
        {
            "api_params": {Kling API 参数},
            "metadata": {...}
        }
        """
        raw = getattr(script, "seedance_prompt", "") or getattr(script, "visual_prompt", "")
        if not raw:
            raise ValueError("script 缺少 seedance_prompt 或 visual_prompt")

        duration = fixed_duration
        if duration is None:
            if hasattr(script, "api_params") and script.api_params:
                duration = script.api_params.get("duration", 5)
            else:
                duration = 5

        aspect_ratio = "9:16"
        if hasattr(script, "api_params") and script.api_params:
            aspect_ratio = script.api_params.get("ratio", "9:16")

        # 收集参考图片
        ref_imgs = []
        if hasattr(script, "reference_images") and script.reference_images:
            ref_imgs = [p for p in script.reference_images if p.startswith(("http://", "https://"))]

        kling_params = convert_seedance_to_kling(
            seedance_prompt=raw,
            duration=duration,
            aspect_ratio=aspect_ratio,
            resolution=self.resolution,
            sound=self.sound,
            reference_images=ref_imgs,
        )

        return {
            "api_params": kling_params,
            "metadata": {
                "provider": "kling",
                "prompt_length": len(raw),
                "is_multi_shots": kling_params.get("multiShots", False),
                "shot_count": len(kling_params.get("multiPrompt", [])),
            },
        }
