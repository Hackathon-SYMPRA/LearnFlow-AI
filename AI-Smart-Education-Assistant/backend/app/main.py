import os
os.environ["CHROMA_TELEMETRY_ANONYMIZED"] = "False"
os.environ["ANONYMIZED_TELEMETRY"] = "False"

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.ai import ai_provider
from app.core.config import settings
from app.core.exceptions import (
    global_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from app.core.limiter import limiter
from app.core.middleware import (
    RequestLoggingMiddleware,
    SecurityHeadersMiddleware,
    TrailingSlashNormalizeMiddleware,
)
from app.db.chromadb import chroma_db
from app.db.mongodb import close_mongo_connection, connect_to_mongo, db as mongo_holder


@asynccontextmanager
async def lifespan(app: FastAPI):
    os.makedirs(settings.UPLOAD_DIRECTORY, exist_ok=True)
    os.makedirs(settings.CHROMADB_PATH, exist_ok=True)
    await connect_to_mongo()
    chroma_db.connect()
    ai_provider.initialize()
    yield
    await close_mongo_connection()


app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan,
)

# Exception Handlers
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Middlewares
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(TrailingSlashNormalizeMiddleware)

# Explicit CORS origins (never wildcard in credentialed browser mode)
origins = [str(origin) for origin in (settings.ALLOWED_ORIGINS or []) if origin and origin != "*"]
if not origins:
    origins = [
        "https://learn-flow-ai-roan.vercel.app",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.api.main import api_router
app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/")
def read_root():
    return {"message": "Welcome to EduMind AI Backend API"}


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get(f"{settings.API_V1_STR}/health/ai")
async def ai_health_check():
    """Live non-sensitive status probe for LLM, embeddings, MongoDB, and ChromaDB (G11)."""
    groq_configured = bool(settings.GROQ_API_KEY)
    gemini_configured = bool(settings.GEMINI_API_KEY)
    mongo_ok = False
    try:
        if mongo_holder.client is not None:
            await mongo_holder.client.admin.command("ping")
            mongo_ok = True
    except Exception:
        mongo_ok = False
    chroma_ok = chroma_db.client is not None

    active_models = (1 if groq_configured else 0) + (1 if gemini_configured else 0)
    is_ready = bool(groq_configured or gemini_configured)
    return {
        "status": "ok" if is_ready else "degraded",
        "data": {
            "isReady": is_ready,
            "activeModels": active_models,
            "providers": {
                "groq": "configured" if groq_configured else "missing",
                "gemini": "configured" if gemini_configured else "missing",
            },
            "storage": {
                "mongodb": "connected" if mongo_ok else "unavailable",
                "chromadb": "connected" if chroma_ok else "unavailable",
            },
        },
    }
