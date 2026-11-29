from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List

class Settings(BaseSettings):
    PROJECT_NAME: str = "EduMind AI - Backend"
    API_V1_STR: str = "/api/v1"
    ENV: str = "development"
    
    # Security
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 hours (< 7-day refresh token)
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    
    # MongoDB
    MONGODB_URI: str
    DATABASE_NAME: str = "edumind_db"
    
    # AI Services
    GEMINI_API_KEY: str
    GROQ_API_KEY: str
    CHROMADB_PATH: str = "./chroma_data"
    
    # File Uploads
    UPLOAD_DIRECTORY: str = "./uploads"
    MAX_UPLOAD_SIZE: int = 10485760 # 10MB
    
    # CORS
    ALLOWED_ORIGINS: List[str] = ["*"]
    
    # Logging
    LOG_LEVEL: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
