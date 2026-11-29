from pydantic import BaseModel, ConfigDict, Field
from typing import Optional
from datetime import datetime, timezone

class FlashcardBase(BaseModel):
    user_id: Optional[str] = None
    subject_id: Optional[str] = None
    document_id: Optional[str] = None
    question: str
    answer: str
    difficulty: str = "Medium"
    is_bookmarked: bool = False
    review_count: int = 0
    last_reviewed: Optional[datetime] = None

class FlashcardInDB(FlashcardBase):
    id: str = Field(alias='_id')
    user_id: str
    created_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)

