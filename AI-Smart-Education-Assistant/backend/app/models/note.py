from datetime import datetime, timezone
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class NoteBase(BaseModel):
    user_id: Optional[str] = None
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=100000)
    document_id: Optional[str] = None
    topic: Optional[str] = Field(default=None, max_length=300)
    subject: Optional[str] = Field(default="General", max_length=120)
    chapter: Optional[str] = Field(default=None, max_length=120)
    academic_level: Optional[str] = Field(default="College", max_length=60)
    language: str = Field(default="English", max_length=40)
    note_type: str = Field(default="Detailed Notes", max_length=60)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    version: int = 1


class NoteCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=100000)
    document_id: Optional[str] = None
    topic: Optional[str] = Field(default=None, max_length=300)
    subject: Optional[str] = Field(default="General", max_length=120)
    chapter: Optional[str] = Field(default=None, max_length=120)
    academic_level: Optional[str] = Field(default="College", max_length=60)
    language: str = Field(default="English", max_length=40)
    note_type: str = Field(default="Detailed Notes", max_length=60)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)

    @field_validator("title", "content")
    @classmethod
    def non_blank(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Field cannot be empty or whitespace only")
        return v.strip()


class NoteUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    content: Optional[str] = Field(default=None, min_length=1, max_length=100000)
    subject: Optional[str] = Field(default=None, max_length=120)
    chapter: Optional[str] = Field(default=None, max_length=120)
    academic_level: Optional[str] = Field(default=None, max_length=60)
    language: Optional[str] = Field(default=None, max_length=40)
    note_type: Optional[str] = Field(default=None, max_length=60)
    expected_version: Optional[int] = None


class NoteInDB(NoteBase):
    id: str = Field(alias="_id")
    user_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    model_config = ConfigDict(populate_by_name=True)
