import logging
import urllib.parse
import re
from motor.motor_asyncio import AsyncIOMotorClient
from app.core.config import settings

logger = logging.getLogger(__name__)

def get_escaped_uri(uri: str) -> str:
    # Split scheme and remainder, escaping only the first userinfo block before the host '@'
    match = re.match(r'^(mongodb(?:\+srv)?://)([^/@]+@)?(.*)$', uri)
    if match and match.group(2):
        prefix = match.group(1)
        user_pass = match.group(2)[:-1]
        suffix = match.group(3)
        if ':' in user_pass:
            username, password = user_pass.split(':', 1)
            username = urllib.parse.quote_plus(urllib.parse.unquote_plus(username))
            password = urllib.parse.quote_plus(urllib.parse.unquote_plus(password))
            return f"{prefix}{username}:{password}@{suffix}"
    return uri

class MongoDB:
    client: AsyncIOMotorClient = None

db = MongoDB()

async def connect_to_mongo():
    safe_uri = get_escaped_uri(settings.MONGODB_URI)
    db.client = AsyncIOMotorClient(safe_uri, serverSelectionTimeoutMS=5000)
    try:
        await db.client.admin.command("ping")
        logger.info("Connected to MongoDB")
        from app.db.indexes import ensure_indexes
        await ensure_indexes(db.client[settings.DATABASE_NAME])
    except Exception as exc:
        logger.warning(f"MongoDB client created but startup ping failed: {exc}")

async def close_mongo_connection():
    if db.client:
        db.client.close()
        db.client = None
        logger.info("Closed MongoDB connection")

def get_database():
    if db.client is None:
        raise RuntimeError("MongoDB client is not initialized. Call connect_to_mongo() first.")
    return db.client[settings.DATABASE_NAME]
