from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, List
from datetime import datetime

class StudyPlannerBase(BaseModel):
    user_id: Optional[str] = None
    exam_date: str
    daily_hours: int = Field(..., ge=1, le=24)
    study_schedule: List[dict] = []
    progress: int = Field(0, ge=0, le=100)
    completion_status: str = 'In Progress'

class StudyPlannerInDB(StudyPlannerBase):
    id: str = Field(alias='_id')
    user_id: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    created_date: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)

