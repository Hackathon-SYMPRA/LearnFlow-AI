from pydantic import BaseModel, ConfigDict, Field
from typing import Optional
from datetime import datetime, timezone

class SubjectBase(BaseModel):
    user_id: Optional[str] = None
    subject_name: str
    subject_code: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None
    document_count: int = 0

class SubjectInDB(SubjectBase):
    id: str = Field(alias='_id')
    user_id: str
    created_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)

