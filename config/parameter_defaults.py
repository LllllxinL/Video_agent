"""参数默认值配置

用户未指定参数时的兜底策略。
"""

# 基础默认值
DEFAULT_PARAMS: dict[str, any] = {
    "duration": 9,
    "resolution": "720p",
    "watermark": False,
    "seed": None,  # None 表示随机
    "generate_audio": False,   # 不暴露给用户，LLM 判断
    "camera_fixed": False,     # 不暴露给用户，默认 false
}

# 平台 → 画幅比例映射
PLATFORM_RATIO_MAP: dict[str, str] = {
    "tiktok": "9:16",
    "instagram": "9:16",
    "xiaohongshu": "3:4",
    "youtube": "16:9",
}

# 分辨率可选值（前端展示用）
RESOLUTION_OPTIONS: list[str] = [
    "480p",
    "720p",
    "1080p",
]

# 用户可自定义的参数列表（暴露给前端）
USER_CUSTOMIZABLE_PARAMS: list[str] = [
    "duration",
    "ratio",
    "resolution",
    "watermark",
    "seed",
    "num_shots",  # 高级选项：强制镜头数
]
