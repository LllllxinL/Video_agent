"""GenerationLog 写入 + 实际成本累计"""

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from src.database import SessionLocal, Project, GenerationLog


def write_gen_log(
    video_id: str,
    provider: str,
    action: str,
    duration_ms: int = 0,
    status: str = "success",
    error_code: Optional[str] = None,
    cost: float = 0.0,
) -> None:
    db = SessionLocal()
    try:
        log = GenerationLog(
            video_id=video_id,
            provider=provider,
            action=action,
            duration_ms=duration_ms,
            status=status,
            error_code=error_code,
            cost=cost,
            timestamp=datetime.utcnow(),
        )
        db.add(log)
        db.commit()
    finally:
        db.close()


def add_actual_cost(project_id: str, cost_delta: float) -> None:
    db = SessionLocal()
    try:
        project = db.query(Project).filter(Project.id == project_id).first()
        if project:
            project.actual_cost = (project.actual_cost or 0.0) + cost_delta
            db.commit()
    finally:
        db.close()


def flush_provider_logs(
    video_id: str,
    provider_name: str,
    gen_logs: list[dict],
) -> None:
    for entry in gen_logs:
        write_gen_log(
            video_id=video_id,
            provider=provider_name,
            action=entry.get("action", "unknown"),
            duration_ms=entry.get("duration_ms", 0),
            status="success" if entry.get("action") in ("completed", "submitted") else "failed",
            error_code=entry.get("error_code"),
            cost=0.0,
        )
