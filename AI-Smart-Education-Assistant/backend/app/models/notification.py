from pydantic import BaseModel, ConfigDict, Field
from typing import Optional
from datetime import datetime, timezone

class NotificationBase(BaseModel):
    user_id: Optional[str] = None
    title: str
    message: str
    category: str = "system"  # system | study | quiz | upload
    is_read: bool = False
    action_url: Optional[str] = None

class NotificationCreate(NotificationBase):
    pass

class NotificationInDB(NotificationBase):
    id: str = Field(alias="_id")
    user_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)
