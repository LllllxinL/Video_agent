"""Pydantic 数据模型"""

from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field


class CreativeInput(BaseModel):
    """用户创意输入"""
    mode: str = "minimal"  # "minimal" / "standard"
    text: str = ""  # 极简模式的一句话
    # 标准模式：通用字段
    subject: str = ""          # 主体（产品/人物/动物/...）
    theme: str = ""            # 主题/内容
    mood: str = ""             # 情绪基调
    audience: str = ""         # 目标受众
    key_elements: List[str] = Field(default_factory=list)  # 关键元素
    reference_images: List[str] = Field(default_factory=list)
    reference_videos: List[str] = Field(default_factory=list)
    reference_audios: List[str] = Field(default_factory=list)
    # 电商场景专属字段（仅标准模式使用）
    product_name: Optional[str] = None
    selling_points: Optional[List[str]] = None


class StructuredInfo(BaseModel):
    """解析后的结构化信息（通用场景化）"""
    scene_type: str = ""       # "commerce" / "entertainment" / "lifestyle" / "education" / "drama" / "generic"
    subject: str = ""          # 主体
    theme: str = ""            # 主题/内容
    mood: str = ""             # 情绪基调
    audience: str = ""         # 目标受众
    key_elements: List[str] = Field(default_factory=list)
    reference_images: List[str] = Field(default_factory=list)
    reference_videos: List[str] = Field(default_factory=list)
    reference_audios: List[str] = Field(default_factory=list)
    product_name: Optional[str] = None
    selling_points: Optional[List[str]] = None


class Scene(BaseModel):
    """分镜"""
    scene_number: int = 0
    description: str = ""
    duration: int = 5
    visual: str = ""


class ScriptDraft(BaseModel):
    """母版脚本（新架构：seedance_prompt 为主，content 为摘要）"""
    scene_type: str = ""
    content: str = ""
    seedance_prompt: str = ""
    reference_images: List[str] = Field(default_factory=list)
    reference_videos: List[str] = Field(default_factory=list)
    reference_audios: List[str] = Field(default_factory=list)
    scenes: List[Scene] = Field(default_factory=list)
    voiceover: str = ""
    visual_prompt: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


class LocalizedScript(BaseModel):
    """本地化后的脚本"""
    id: str = ""
    project_id: str = ""
    variant_index: int = 0
    region: str = ""           # "korea" / "taiwan"
    platform: str = ""         # "tiktok" / "instagram"
    content: str = ""
    seedance_prompt: str = ""
    scene_type: str = ""       # 继承自 ScriptDraft，用于 motion control
    reference_images: List[str] = Field(default_factory=list)
    reference_videos: List[str] = Field(default_factory=list)
    reference_audios: List[str] = Field(default_factory=list)
    visual_prompt: str = ""
    scenes: List[Scene] = Field(default_factory=list)
    style_tags: List[str] = Field(default_factory=list)
    api_params: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    qa_result: Dict[str, Any] = Field(default_factory=dict)
    status: str = "pending"


class PlatformParams(BaseModel):
    """平台参数"""
    ratio: str = "9:16"
    duration: int = 9
    resolution: str = "720p"
    max_chars: int = 150
    style: str = ""


class VideoTask(BaseModel):
    """视频生成任务"""
    script_id: str = ""
    provider: str = "mock"
    prompt: str = ""
    negative_prompt: str = ""
    seed: int = 42
    aspect_ratio: str = "9:16"
    duration: int = 9
    resolution: str = "720p"
    reference_images: List[str] = Field(default_factory=list)
    reference_videos: List[str] = Field(default_factory=list)
    reference_audios: List[str] = Field(default_factory=list)
    audio_type: str = "auto"
    camera_motion: str = "auto"


class GenerationResult(BaseModel):
    """视频生成结果"""
    status: str = ""
    file_path: Optional[str] = None
    video_url: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    cost: float = 0.0
    duration_ms: int = 0


class GenerationReport(BaseModel):
    """生成报告"""
    project_id: str = ""
    total_scripts: int = 0
    completed_videos: int = 0
    failed_videos: int = 0
    skipped_videos: int = 0
    estimated_cost: float = 0.0
    actual_cost: float = 0.0
    platform_distribution: Dict[str, int] = Field(default_factory=dict)
    error_summary: List[Dict[str, Any]] = Field(default_factory=list)
