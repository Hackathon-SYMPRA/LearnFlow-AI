from typing import Optional
from datetime import datetime, timedelta, timezone
import jwt
from jwt.exceptions import InvalidTokenError
from fastapi import HTTPException, status
from app.repositories.user import user_repo
from app.models.user import UserInDB, UserCreate
from app.core.config import settings
from app.core.security import verify_password, hash_token, mark_token_revoked, is_token_revoked_in_memory
from app.db.mongodb import get_database

class AuthService:
    def __init__(self):
        self.user_repo = user_repo

    async def authenticate_user(self, email: str, password: str) -> Optional[UserInDB]:
        user = await self.user_repo.get_by_email(email)
        if not user:
            return None
        if getattr(user, "status", "Active") != "Active":
            return None
        if not verify_password(password, user.hashed_password):
            return None
            
        now = datetime.now(timezone.utc)
        updated_user = await self.user_repo.update(user.id, {"last_login": now})
        return updated_user
        
    async def register_user(self, user_in: UserCreate) -> UserInDB:
        user = await self.user_repo.get_by_email(user_in.email)
        if user:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User with this email already exists"
            )
        try:
            return await self.user_repo.create(user_in)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc)
            ) from exc

    async def revoke_token(self, token: str) -> None:
        if not token:
            return
        mark_token_revoked(token)
        try:
            db = get_database()
            await db["revoked_tokens"].update_one(
                {"_id": hash_token(token)},
                {"$set": {"revoked_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
        except Exception:
            pass

    async def is_token_revoked(self, token: str) -> bool:
        if is_token_revoked_in_memory(token):
            return True
        try:
            db = get_database()
            doc = await db["revoked_tokens"].find_one({"_id": hash_token(token)})
            if doc:
                mark_token_revoked(token)
                return True
        except Exception:
            pass
        return False

    def create_password_reset_token(self, user_id: str, email: str) -> str:
        expire = datetime.now(timezone.utc) + timedelta(minutes=30)
        payload = {
            "exp": expire,
            "sub": str(user_id),
            "email": email,
            "type": "password_reset",
        }
        return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)

    async def verify_and_reset_password(self, token: str, new_password: str) -> bool:
        if await self.is_token_revoked(token):
            return False
        try:
            payload = jwt.decode(
                token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM]
            )
            if payload.get("type") != "password_reset":
                return False
            user_id = payload.get("sub")
            if not user_id:
                return False
        except InvalidTokenError:
            return False

        user = await self.user_repo.get_by_id(user_id)
        if not user or getattr(user, "status", "Active") != "Active":
            return False

        await self.user_repo.update(user_id, {"password": new_password})
        await self.revoke_token(token)
        return True

auth_service = AuthService()
