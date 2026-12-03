from datetime import datetime, timezone
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class MockTestItem(BaseModel):
    index: int
    question: str
    difficulty: str = "Medium"
    answer: Optional[str] = None
    verdict: Optional[str] = None  # Correct | Partial | Incorrect | Skipped
    score: float = 0.0
    max_score: float = 10.0
    topic: str = "General"
    rubric_notes: str = ""
    missing_points: List[str] = []
    model_answer: str = ""
    improvement_tip: str = ""
    idempotency_key: Optional[str] = None
    asked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    answered_at: Optional[datetime] = None


class MockTestBase(BaseModel):
    user_id: Optional[str] = None
    title: str = "AI Oral Mock Test"
    document_id: Optional[str] = None
    note_id: Optional[str] = None
    language: str = "English"
    difficulty: str = "Medium"
    adaptive_difficulty: bool = True
    max_questions: int = Field(default=5, ge=1, le=20)
    status: str = "Active"  # Active | Completed | Interrupted
    current_question: Optional[str] = None
    asked_questions: List[str] = []
    items: List[MockTestItem] = []
    total_questions: int = 0
    attempted_questions: int = 0
    correct_count: int = 0
    partial_count: int = 0
    incorrect_count: int = 0
    total_score: float = 0.0
    max_total_score: float = 0.0
    percentage: float = 0.0
    performance_level: str = "In Progress"
    strong_topics: List[str] = []
    weak_topics: List[str] = []
    recommendations: List[str] = []
    completed_at: Optional[datetime] = None


class MockTestInDB(MockTestBase):
    id: str = Field(alias="_id")
    user_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    model_config = ConfigDict(populate_by_name=True)
