from datetime import datetime
from typing import Any, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class StudyTask(BaseModel):
    id: str
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    subject: str = Field(default="General", max_length=120)
    priority: str = Field(default="Medium")
    date: str
    task_date: Optional[str] = None
    deadline: Optional[str] = None
    start_time: str = Field(default="09:00")
    end_time: Optional[str] = None
    time: Optional[str] = None
    duration_minutes: int = Field(default=60, ge=5, le=720)
    duration: Optional[int] = None
    scheduled_at: Optional[str] = None
    status: str = Field(default="pending")
    completed: bool = False
    completed_at: Optional[str] = None
    tz_offset_minutes: int = 0
    createdAt: Optional[str] = None
    created_at: Optional[str] = None
    source: Optional[str] = None


class StudyPlannerBase(BaseModel):
    user_id: Optional[str] = None
    exam_date: str
    daily_hours: float = Field(default=2.0, ge=0.5, le=24.0)
    study_schedule: List[dict[str, Any]] = Field(default_factory=list)
    progress: int = Field(0, ge=0, le=100)
    completion_status: str = "In Progress"
    tz_offset_minutes: int = 0
    idempotency_key: Optional[str] = None


class StudyPlannerInDB(StudyPlannerBase):
    id: str = Field(alias="_id")
    user_id: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    created_date: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)
