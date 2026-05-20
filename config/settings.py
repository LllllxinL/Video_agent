"""全局配置"""

import os
from pathlib import Path
from dotenv import load_dotenv

# 从项目根目录加载 .env（兼容不同工作目录）
env_path = Path(__file__).parent.parent / ".env"
load_dotenv(dotenv_path=env_path, override=True)

# LLM (DeepSeek)
LLM_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
LLM_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
LLM_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

# 视频生成
KLING_API_KEY = os.getenv("KLING_API_KEY", "")
KLING_API_SECRET = os.getenv("KLING_API_SECRET", "")

# Seedance 配置
SEEDANCE_API_KEY = os.getenv("SEEDANCE_API_KEY", os.getenv("SEAWEED_API_KEY", ""))
SEEDANCE_BASE_URL = os.getenv("SEEDANCE_BASE_URL", "https://mm-internal-cn.leonecloud.com")
SEEDANCE_MODEL = os.getenv("SEEDANCE_MODEL", "doubao-seedance-2-0-260128")

# Kling 配置（与 Seedance 共享中转站，默认回退到 SEEDANCE 配置）
KLING_API_KEY = os.getenv("KLING_API_KEY", "")
KLING_BASE_URL = os.getenv("KLING_BASE_URL", "https://mm-internal-cn.leonecloud.com")
KLING_MODEL = os.getenv("KLING_MODEL", "kling-3.0")

# 生成模式（mock=测试, full=Seedance）
DEFAULT_MODE = "mock"

# 并发与限流
MAX_CONCURRENT_GENERATIONS = int(os.getenv("MAX_CONCURRENT_GENERATIONS", "5"))
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "20"))
MAX_POLL_ATTEMPTS = int(os.getenv("MAX_POLL_ATTEMPTS", "30"))

# 成本与熔断
MIN_BALANCE_THRESHOLD = float(os.getenv("MIN_BALANCE_THRESHOLD", "100.0"))
VIDEO_COST_ESTIMATE = float(os.getenv("VIDEO_COST_ESTIMATE", "2.5"))

# 其他
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./video_agent.db")
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "./output")

# Prompt 限制
MAX_PROMPT_CHARS = 800

# 负向提示词
NEGATIVE_PROMPT = (
    "deformed, distorted, disfigured, poorly drawn, bad anatomy, "
    "wrong anatomy, extra limb, missing limb, floating limbs, "
    "mutated hands, poorly drawn hands, blurry, low quality, "
    "worst quality, ugly, duplicate, watermark, signature, text, "
    "logo, cropped, out of frame, extra fingers, fused fingers, "
    "too many fingers, long neck, cross-eyed"
)

# 错误处理策略
ERROR_STRATEGY = {
    "RATE_LIMIT_EXCEEDED": {"retry": True, "max_retries": 3, "backoff": 60},
    "SERVER_ERROR": {"retry": True, "max_retries": 3, "backoff": 30},
    "TIMEOUT": {"retry": True, "max_retries": 3, "backoff": 30},
    "NETWORK_ERROR": {"retry": True, "max_retries": 3, "backoff": 15},
    "CONTENT_FILTER_VIOLATION": {"retry": False, "alert": "内容违规，已跳过"},
    "PROMPT_TOO_LONG": {"retry": False, "alert": "Prompt超限，已自动压缩"},
    "INVALID_PARAMETER": {"retry": False, "alert": "参数错误"},
    "INSUFFICIENT_BALANCE": {"retry": False, "alert": "余额不足，已暂停所有任务"},
    "UNKNOWN": {"retry": True, "max_retries": 1, "backoff": 30},
}
