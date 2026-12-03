from datetime import datetime, timezone
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class FlashcardBase(BaseModel):
    user_id: Optional[str] = None
    subject_id: Optional[str] = None
    subject: Optional[str] = None
    topic: Optional[str] = None
    deck_name: str = "General Deck"
    document_id: Optional[str] = None
    document_ids: List[str] = Field(default_factory=list)
    note_id: Optional[str] = None
    source_excerpt: Optional[str] = None
    source_type: str = "document"
    language: str = "English"
    question: str
    answer: str
    difficulty: str = "Medium"
    is_bookmarked: bool = False
    review_count: int = 0
    last_reviewed: Optional[datetime] = None
    repetitions: int = 0
    interval_days: int = 0
    ease_factor: float = 2.5
    next_review_date: Optional[datetime] = None
    mastery_state: str = "new"
    last_quality: Optional[int] = None
    last_rating: Optional[str] = None
    idempotency_key: Optional[str] = None


class FlashcardInDB(FlashcardBase):
    id: str = Field(alias="_id")
    user_id: str
    created_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)
