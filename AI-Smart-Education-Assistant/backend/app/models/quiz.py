from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone


class QuizBase(BaseModel):
    user_id: Optional[str] = None
    subject_id: Optional[str] = None
    title: Optional[str] = None
    topic: Optional[str] = None
    difficulty: str = "Medium"
    question_types: List[str] = ["mcq"]
    total_questions: int = 0
    questions: List[Dict[str, Any]] = []
    answers: Optional[Dict[str, Any]] = None
    draft_answers: Optional[Dict[str, Any]] = None
    question_results: Optional[List[Dict[str, Any]]] = None
    attempts: List[Dict[str, Any]] = []
    weak_topics: List[Dict[str, Any]] = []
    strong_topics: List[Dict[str, Any]] = []
    score: Optional[int] = None
    percentage: Optional[float] = None
    duration: Optional[int] = None
    exam_mode: bool = False
    exam_duration_seconds: Optional[int] = None
    started_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    note_id: Optional[str] = None
    document_ids: List[str] = []
    idempotency_key: Optional[str] = None


class QuizInDB(QuizBase):
    id: str = Field(alias="_id")
    user_id: str
    created_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)
