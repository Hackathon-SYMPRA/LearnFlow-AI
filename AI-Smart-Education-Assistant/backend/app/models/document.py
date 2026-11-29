from pydantic import BaseModel, ConfigDict, Field
from typing import Optional
from datetime import datetime, timezone

class DocumentBase(BaseModel):
    subject_id: Optional[str] = None
    file_name: str
    original_name: str
    file_type: str
    file_size: int
    storage_path: str

class DocumentCreate(DocumentBase):
    user_id: str

class DocumentUpdate(BaseModel):
    original_name: Optional[str] = None
    subject_id: Optional[str] = None
    is_favorite: Optional[bool] = None
    processing_status: Optional[str] = None
    ocr_status: Optional[str] = None
    embedding_status: Optional[str] = None
    total_pages: Optional[int] = None

class DocumentInDB(DocumentBase):
    id: str = Field(alias="_id")
    user_id: str
    is_favorite: bool = False
    total_pages: Optional[int] = None
    upload_date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    processing_status: str = "Pending"
    ocr_status: str = "Pending"
    embedding_status: str = "Pending"

    model_config = ConfigDict(populate_by_name=True)

class DocumentResponse(BaseModel):
    id: str
    subject_id: Optional[str] = None
    file_name: str
    original_name: str
    file_type: str
    file_size: int
    is_favorite: bool = False
    total_pages: Optional[int] = None
    upload_date: datetime
    processing_status: str
    ocr_status: str
    embedding_status: str

    model_config = ConfigDict(populate_by_name=True)
