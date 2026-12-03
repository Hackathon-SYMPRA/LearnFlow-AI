from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, List, Any, Dict
from datetime import datetime, timezone


class ChatBase(BaseModel):
    user_id: Optional[str] = None
    title: str
    messages: List[dict] = []
    document_ids: List[str] = []
    chat_type: str = "General"
    language: str = "English"
    is_pinned: bool = False
    is_shared: bool = False
    share_id: Optional[str] = None
    shared_at: Optional[datetime] = None
    topics: List[str] = []
    citations: List[Dict[str, Any]] = []
    grounded: bool = False
    total_questions: int = 0
    total_tokens: int = 0


class ChatInDB(ChatBase):
    id: str = Field(alias="_id")
    user_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_date: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)


class ChatMessageBase(BaseModel):
    chat_id: str
    user_id: Optional[str] = None
    role: str
    content: str
    citations: List[Dict[str, Any]] = []
    topics: List[str] = []
    grounded: bool = False
    idempotency_key: Optional[str] = None


class ChatMessageInDB(ChatMessageBase):
    id: str = Field(alias="_id")
    user_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    model_config = ConfigDict(populate_by_name=True)
