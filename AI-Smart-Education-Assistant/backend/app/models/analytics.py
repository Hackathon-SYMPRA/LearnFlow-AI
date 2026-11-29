from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, List
from datetime import datetime

class AnalyticsBase(BaseModel):
    user_id: Optional[str] = None
    total_study_hours: float = 0.0
    total_chats: int = 0
    quiz_average: float = 0.0
    weak_topics: List[str] = []
    strong_topics: List[str] = []
    learning_streak: int = 0

class AnalyticsInDB(AnalyticsBase):
    id: str = Field(alias='_id')
    user_id: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    created_date: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)

