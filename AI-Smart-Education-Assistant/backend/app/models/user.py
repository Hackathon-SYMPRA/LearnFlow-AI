from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from typing import Dict, List, Optional
from datetime import datetime
import re


def _normalize_email(v: str) -> str:
    if isinstance(v, str):
        return v.strip().lower()
    return v


class UserBase(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=1, max_length=120)
    college: Optional[str] = Field(None, max_length=150)
    course: Optional[str] = Field(None, max_length=150)
    semester: Optional[str] = Field(None, max_length=50)
    avatar: Optional[str] = Field(None, max_length=500)
    default_subject: Optional[str] = Field(None, max_length=120)
    daily_study_goal: Optional[float] = Field(default=4.0, ge=0.5, le=24.0)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, v: str) -> str:
        cleaned = _normalize_email(v)
        if isinstance(cleaned, str) and len(cleaned) > 254:
            raise ValueError("Email exceeds maximum length of 254 characters")
        return cleaned


class UserCreate(UserBase):
    password: str
    confirm_password: str

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long")
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password must not exceed 72 bytes")
        if not re.search(r"[A-Z]", v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not re.search(r"[a-z]", v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not re.search(r"[0-9]", v):
            raise ValueError("Password must contain at least one number")
        if not re.search(r"[!@#$%^&*(),.?\":{}|<>\-_+=]", v):
            raise ValueError("Password must contain at least one special character")
        return v

    @field_validator("confirm_password")
    @classmethod
    def passwords_match(cls, v, info):
        if "password" in info.data and v != info.data["password"]:
            raise ValueError("Passwords do not match")
        return v


class UserUpdate(BaseModel):
    """Profile fields editable via PATCH /users/profile (email/role/status excluded; use /users/email-change)."""
    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(None, min_length=1, max_length=120)
    college: Optional[str] = Field(None, max_length=150)
    course: Optional[str] = Field(None, max_length=150)
    semester: Optional[str] = Field(None, max_length=50)
    avatar: Optional[str] = Field(None, max_length=500)
    default_subject: Optional[str] = Field(None, max_length=120)
    daily_study_goal: Optional[float] = Field(None, ge=0.5, le=24.0)

    @field_validator("full_name")
    @classmethod
    def non_blank_name(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("Full name cannot be empty")
        return v.strip() if v is not None else v


class EmailChangeRequest(BaseModel):
    new_email: EmailStr
    current_password: str

    @field_validator("new_email", mode="before")
    @classmethod
    def clean_new_email(cls, v: str) -> str:
        return _normalize_email(v)


class UserInDB(UserBase):
    id: str = Field(alias="_id")
    hashed_password: str
    role: str = "Student"
    status: str = "Active"
    is_verified: bool = True
    token_version: int = 1
    password_changed_at: Optional[datetime] = None
    oauth_providers: Dict[str, str] = Field(default_factory=dict)
    totp_enabled: bool = False
    totp_secret: Optional[str] = None
    totp_backup_codes: List[str] = Field(default_factory=list)
    failed_login_attempts: int = 0
    locked_until: Optional[datetime] = None
    email_verify_code_hash: Optional[str] = None
    email_verify_code_expires_at: Optional[datetime] = None
    email_verify_attempts: int = 0
    created_at: datetime
    updated_at: datetime
    last_login: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)


class UserResponse(UserBase):
    id: str
    role: str = "Student"
    status: str = "Active"
    is_verified: bool = True
    totp_enabled: bool = False
    created_at: datetime
    updated_at: datetime
    last_login: Optional[datetime] = None

    model_config = ConfigDict(populate_by_name=True)


class ChangePassword(BaseModel):
    current_password: str
    new_password: str
    confirm_new_password: str

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        return UserCreate.validate_password_strength(v)

    @field_validator("confirm_new_password")
    @classmethod
    def passwords_match(cls, v, info):
        if "new_password" in info.data and v != info.data["new_password"]:
            raise ValueError("Passwords do not match")
        return v


class ForgotPassword(BaseModel):
    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def clean_forgot_email(cls, v: str) -> str:
        return _normalize_email(v)


class ResetPassword(BaseModel):
    token: str
    new_password: str
    confirm_new_password: str

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        return UserCreate.validate_password_strength(v)

    @field_validator("confirm_new_password")
    @classmethod
    def passwords_match(cls, v, info):
        if "new_password" in info.data and v != info.data["new_password"]:
            raise ValueError("Passwords do not match")
        return v
