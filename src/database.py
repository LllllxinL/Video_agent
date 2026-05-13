"""SQLAlchemy 数据库模型"""

import uuid
from datetime import datetime
from sqlalchemy import create_engine, Column, String, Integer, Float, Boolean, DateTime, Text, JSON, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship

from config.settings import DATABASE_URL

Base = declarative_base()
engine = create_engine(DATABASE_URL, echo=False)
SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


class DatabaseSession:
    """数据库会话上下文管理器"""
    def __init__(self):
        self.db = SessionLocal()

    def __enter__(self):
        return self.db

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self.db.rollback()
        else:
            self.db.commit()
        self.db.close()
        return False


def get_db():
    """获取数据库会话（保留旧接口兼容）"""
    return DatabaseSession()


def init_db():
    """初始化数据库（创建所有表）"""
    Base.metadata.create_all(bind=engine)


class Project(Base):
    """项目/批次表"""
    __tablename__ = "projects"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4())[:8])
    name = Column(String, nullable=True)
    input_mode = Column(String, default="minimal")  # "minimal" / "standard"
    raw_input = Column(Text)
    creative_info = Column(JSON, default=dict)
    draft_script = Column(JSON, default=dict)
    draft_approved = Column(Boolean, default=False)
    status = Column(String, default="draft")  # "draft" / "generating" / "completed" / "failed"
    total_scripts = Column(Integer, default=0)
    completed_videos = Column(Integer, default=0)
    estimated_cost = Column(Float, default=0.0)
    actual_cost = Column(Float, default=0.0)
    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    scripts = relationship("Script", back_populates="project", cascade="all, delete-orphan")
    videos = relationship("Video", back_populates="project", cascade="all, delete-orphan")


class Script(Base):
    """脚本表"""
    __tablename__ = "scripts"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4())[:12])
    project_id = Column(String, ForeignKey("projects.id"))
    variant_index = Column(Integer, default=0)
    region = Column(String)  # "korea" / "taiwan"
    platform = Column(String)  # "tiktok" / "instagram"
    content = Column(Text)
    seedance_prompt = Column(Text)  # 标签式时间轴 prompt，直接喂 Seedance
    visual_prompt = Column(Text)  # 已废弃，保留兼容
    scenes = Column(JSON, default=list)
    qa_result = Column(JSON, default=dict)
    status = Column(String, default="pending")  # "pending" / "qa_passed" / "qa_warning" / "blocked" / "completed"
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project", back_populates="scripts")
    video = relationship("Video", back_populates="script", uselist=False)


class Video(Base):
    """视频表"""
    __tablename__ = "videos"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4())[:12])
    script_id = Column(String, ForeignKey("scripts.id"), unique=True)
    project_id = Column(String, ForeignKey("projects.id"))
    provider = Column(String, default="mock")  # "kling" / "seedance" / "mock"
    task_id = Column(String, nullable=True)
    file_path = Column(String, nullable=True)
    video_url = Column(String, nullable=True)
    duration = Column(Integer, nullable=True)
    resolution = Column(String, nullable=True)
    aspect_ratio = Column(String, nullable=True)
    cost = Column(Float, default=0.0)
    status = Column(String, default="pending")  # "pending" / "processing" / "completed" / "failed" / "skipped"
    error_code = Column(String, nullable=True)
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    script = relationship("Script", back_populates="video")
    project = relationship("Project", back_populates="videos")
    logs = relationship("GenerationLog", back_populates="video", cascade="all, delete-orphan")


class GenerationLog(Base):
    """生成日志表（监控用）"""
    __tablename__ = "generation_logs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4())[:12])
    video_id = Column(String, ForeignKey("videos.id"))
    provider = Column(String)
    action = Column(String)  # "submit" / "poll" / "retry" / "failed" / "success"
    duration_ms = Column(Integer, nullable=True)
    status = Column(String)  # "success" / "failed"
    error_code = Column(String, nullable=True)
    cost = Column(Float, default=0.0)
    timestamp = Column(DateTime, default=datetime.utcnow)

    video = relationship("Video", back_populates="logs")
