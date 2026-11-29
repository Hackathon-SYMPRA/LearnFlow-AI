import asyncio
from datetime import datetime, timezone
from fastapi import APIRouter, Depends
import psutil
from app.api.deps import get_current_user
from app.core.config import settings
from app.db.chromadb import chroma_db
from app.db.mongodb import db
from app.models.user import UserInDB
from app.schemas.response import SuccessResponse

router = APIRouter()

@router.get("/system", response_model=SuccessResponse)
async def system_monitoring(current_user: UserInDB = Depends(get_current_user)):
    cpu_usage = await asyncio.to_thread(psutil.cpu_percent, 0.1)
    ram = psutil.virtual_memory()
    disk = psutil.disk_usage('/')

    database_health = "unhealthy"
    if db.client is not None:
        try:
            await db.client.admin.command("ping")
            database_health = "ok"
        except Exception:
            database_health = "error"

    gemini_availability = "configured" if bool(settings.GEMINI_API_KEY) else "missing_key"
    chromadb_health = "ok" if chroma_db.client is not None else "uninitialized"

    data = {
        "cpu_usage_percent": cpu_usage,
        "ram_usage_percent": ram.percent,
        "disk_usage_percent": disk.percent,
        "database_health": database_health,
        "chromadb_health": chromadb_health,
        "gemini_availability": gemini_availability,
        "timestamp": datetime.now(timezone.utc),
    }

    return SuccessResponse(message="System monitoring data retrieved successfully", data=data)
