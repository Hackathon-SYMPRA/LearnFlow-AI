from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List


class Settings(BaseSettings):
    PROJECT_NAME: str = "EduMind AI - Backend"
    API_V1_STR: str = "/api/v1"
    ENV: str = "development"

    # Security
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    REMEMBER_ME_REFRESH_DAYS: int = 30
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"

    # MongoDB
    MONGODB_URI: str
    DATABASE_NAME: str = "edumind_db"

    # AI Services
    GEMINI_API_KEY: str
    GROQ_API_KEY: str
    CHROMADB_PATH: str = "./chroma_data"

    # File Uploads & Quotas
    UPLOAD_DIRECTORY: str = "./uploads"
    MAX_UPLOAD_SIZE: int = 10485760  # 10 MB per file
    USER_STORAGE_QUOTA_BYTES: int = 5 * 1024 * 1024 * 1024  # 5 GB per user

    # CORS — explicit frontend origins (wildcard avoided in credentials mode)
    ALLOWED_ORIGINS: List[str] = [
        "https://learn-flow-ai-roan.vercel.app",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    FRONTEND_URL: str = "https://learn-flow-ai-roan.vercel.app"

    # Pluggable Email / SMTP + HTTPS API fallback (Brevo / Resend bypass blocked SMTP ports on PaaS)
    RESEND_API_KEY: str = ""
    BREVO_API_KEY: str = ""
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "noreply@learnflow.ai"
    SMTP_USE_TLS: bool = True

    # OAuth2 (Google & GitHub)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""
    OAUTH_REDIRECT_BASE_URL: str = "http://localhost:8000"

    # Logging
    LOG_LEVEL: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
