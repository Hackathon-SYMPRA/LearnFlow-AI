from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone

class QuizBase(BaseModel):
    user_id: Optional[str] = None
    subject_id: Optional[str] = None
    title: Optional[str] = None
    topic: Optional[str] = None
    difficulty: str
    total_questions: int
    questions: List[Dict[str, Any]] = []
    answers: Optional[Dict[str, Any]] = None
    score: Optional[int] = None
    percentage: Optional[float] = None
    duration: Optional[int] = None

class QuizInDB(QuizBase):
    id: str = Field(alias='_id')
    user_id: str
    created_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)

