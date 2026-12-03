from datetime import datetime, timezone
from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class SettingsBase(BaseModel):
    user_id: Optional[str] = None
    theme: str = "dark"
    compact_mode: bool = False
    reduce_animations: bool = False
    study_reminders: bool = True
    ai_suggestions: bool = True
    quiz_results: bool = True
    flashcard_reviews: bool = True
    marketing_emails: bool = False
    voice_input: bool = True
    ai_voice_responses: bool = True
    voice_speed: str = "Normal"
    always_include_citations: bool = True
    use_simplified_language: bool = False
    adaptive_difficulty: bool = True
    response_detail_level: str = "Balanced"
    language: str = "English"
    default_subject: Optional[str] = None
    daily_study_goal: str = "4 hours"
    preferred_subjects: List[str] = []
    two_factor_enabled: bool = False
    active_session_logs: bool = True
    version: int = 1


class SettingsUpdate(BaseModel):
    theme: Optional[Literal["light", "dark"]] = None
    compact_mode: Optional[bool] = None
    reduce_animations: Optional[bool] = None
    study_reminders: Optional[bool] = None
    ai_suggestions: Optional[bool] = None
    quiz_results: Optional[bool] = None
    flashcard_reviews: Optional[bool] = None
    marketing_emails: Optional[bool] = None
    voice_input: Optional[bool] = None
    ai_voice_responses: Optional[bool] = None
    voice_speed: Optional[Literal["Slow", "Normal", "Fast"]] = None
    always_include_citations: Optional[bool] = None
    use_simplified_language: Optional[bool] = None
    adaptive_difficulty: Optional[bool] = None
    response_detail_level: Optional[Literal["Concise", "Balanced", "Detailed"]] = None
    language: Optional[Literal["English", "Hindi", "Marathi"]] = None
    default_subject: Optional[str] = Field(None, max_length=120)
    daily_study_goal: Optional[str] = Field(None, max_length=50)
    preferred_subjects: Optional[List[str]] = None
    two_factor_enabled: Optional[bool] = None
    active_session_logs: Optional[bool] = None
    expected_version: Optional[int] = None


class SettingsInDB(SettingsBase):
    id: str = Field(alias="_id")
    user_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    model_config = ConfigDict(populate_by_name=True)
