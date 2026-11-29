from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, List
from datetime import datetime, timezone

class ChatBase(BaseModel):
    user_id: Optional[str] = None
    title: str
    messages: List[dict] = []
    document_ids: List[str] = []
    chat_type: str = "General"
    is_pinned: bool = False
    total_questions: int = 0
    total_tokens: int = 0

class ChatInDB(ChatBase):
    id: str = Field(alias='_id')
    user_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_date: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)

