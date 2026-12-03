from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta, timezone
import hmac
import secrets
import uuid
import jwt
from jwt.exceptions import InvalidTokenError
from fastapi import HTTPException, status
from app.repositories.user import user_repo
from app.models.user import UserInDB, UserCreate
from app.core.config import settings
from app.core.security import (
    verify_password,
    hash_token,
    mark_token_revoked,
    is_token_revoked_in_memory,
    create_purpose_token,
    verify_totp_code,
)
from app.db.mongodb import get_database

_MAX_FAILED_ATTEMPTS = 5
_LOCKOUT_MINUTES = 15


def _as_aware_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class AuthService:
    def __init__(self):
        self.user_repo = user_repo

    async def authenticate_user(self, email: str, password: str) -> Optional[UserInDB]:
        user = await self.user_repo.get_by_email(email)
        if not user:
            return None
        if getattr(user, "status", "Active") != "Active":
            return None

        now = datetime.now(timezone.utc)
        locked_until = _as_aware_utc(getattr(user, "locked_until", None))
        if locked_until and locked_until > now:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Account temporarily locked due to repeated failed login attempts. Try again later.",
            )

        if not verify_password(password, user.hashed_password):
            attempts = int(getattr(user, "failed_login_attempts", 0) or 0) + 1
            upd: Dict[str, Any] = {"failed_login_attempts": attempts}
            if attempts >= _MAX_FAILED_ATTEMPTS:
                upd["locked_until"] = now + timedelta(minutes=_LOCKOUT_MINUTES)
            await self.user_repo.update(user.id, upd)
            return None

        return await self.user_repo.update(
            user.id,
            {"last_login": now, "failed_login_attempts": 0, "locked_until": None},
        )

    async def register_user(self, user_in: UserCreate, *, is_verified: bool = True) -> UserInDB:
        user = await self.user_repo.get_by_email(user_in.email)
        if user:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User with this email already exists",
            )
        try:
            return await self.user_repo.create(user_in, is_verified=is_verified)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    async def revoke_token(self, token: str) -> None:
        if not token:
            return
        mark_token_revoked(token)
        tok_hash = hash_token(token)
        try:
            db = get_database()
            await db["revoked_tokens"].update_one(
                {"_id": tok_hash},
                {"$set": {"revoked_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
            await db["refresh_tokens"].update_one(
                {"_id": tok_hash},
                {"$set": {"revoked": True, "revoked_at": datetime.now(timezone.utc)}},
            )
        except Exception:
            pass

    async def revoke_all_user_sessions(self, user_id: str) -> None:
        now = datetime.now(timezone.utc)
        try:
            db = get_database()
            cursor = db["refresh_tokens"].find({"user_id": str(user_id), "revoked": False})
            rows = await cursor.to_list(length=500)
            await db["refresh_tokens"].update_many(
                {"user_id": str(user_id)},
                {"$set": {"revoked": True, "revoked_at": now}},
            )
            await db["sessions"].update_many(
                {"user_id": str(user_id)},
                {"$set": {"revoked": True, "revoked_at": now}},
            )
            for row in rows:
                if row.get("_id"):
                    await db["revoked_tokens"].update_one(
                        {"_id": row["_id"]},
                        {"$set": {"revoked_at": now}},
                        upsert=True,
                    )
        except Exception:
            pass

    async def store_refresh_token(
        self,
        refresh_token: str,
        user_id: str,
        session_id: Optional[str],
        expires_at: datetime,
    ) -> None:
        try:
            db = get_database()
            await db["refresh_tokens"].update_one(
                {"_id": hash_token(refresh_token)},
                {
                    "$set": {
                        "user_id": str(user_id),
                        "session_id": session_id,
                        "expires_at": expires_at,
                        "revoked": False,
                        "created_at": datetime.now(timezone.utc),
                    }
                },
                upsert=True,
            )
        except Exception:
            pass

    async def create_login_session(
        self,
        user_id: str,
        user_agent: Optional[str],
        ip_address: Optional[str],
    ) -> str:
        session_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        try:
            db = get_database()
            await db["sessions"].insert_one(
                {
                    "_id": session_id,
                    "user_id": str(user_id),
                    "user_agent": (user_agent or "Unknown")[:250],
                    "ip_address": (ip_address or "unknown")[:64],
                    "created_at": now,
                    "last_seen": now,
                    "revoked": False,
                }
            )
        except Exception:
            pass
        return session_id

    async def list_sessions(self, user_id: str) -> List[Dict[str, Any]]:
        try:
            db = get_database()
            cursor = db["sessions"].find({"user_id": str(user_id), "revoked": False}).limit(50)
            rows = await cursor.to_list(length=50)
            rows.sort(key=lambda r: r.get("last_seen") or r.get("created_at") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
            return [
                {
                    "id": str(r["_id"]),
                    "user_agent": r.get("user_agent", "Unknown"),
                    "ip_address": r.get("ip_address", "unknown"),
                    "created_at": r.get("created_at"),
                    "last_seen": r.get("last_seen"),
                }
                for r in rows
            ]
        except Exception:
            return []

    async def revoke_session(self, user_id: str, session_id: str) -> bool:
        now = datetime.now(timezone.utc)
        try:
            db = get_database()
            res = await db["sessions"].update_one(
                {"_id": session_id, "user_id": str(user_id)},
                {"$set": {"revoked": True, "revoked_at": now}},
            )
            cursor = db["refresh_tokens"].find({"user_id": str(user_id), "session_id": session_id})
            for rt in await cursor.to_list(length=50):
                await db["revoked_tokens"].update_one(
                    {"_id": rt["_id"]},
                    {"$set": {"revoked_at": now}},
                    upsert=True,
                )
            await db["refresh_tokens"].update_many(
                {"user_id": str(user_id), "session_id": session_id},
                {"$set": {"revoked": True, "revoked_at": now}},
            )
            return res.matched_count > 0
        except Exception:
            return False

    async def is_session_revoked(self, session_id: str) -> bool:
        try:
            db = get_database()
            doc = await db["sessions"].find_one({"_id": session_id})
            return bool(doc and doc.get("revoked"))
        except Exception:
            return False

    async def is_token_revoked(self, token: str) -> bool:
        if is_token_revoked_in_memory(token):
            return True
        try:
            db = get_database()
            tok_hash = hash_token(token)
            doc = await db["revoked_tokens"].find_one({"_id": tok_hash})
            if doc:
                mark_token_revoked(token)
                return True
            rt = await db["refresh_tokens"].find_one({"_id": tok_hash})
            if rt and rt.get("revoked"):
                mark_token_revoked(token)
                return True
        except Exception:
            pass
        return False

    def create_password_reset_token(self, user_id: str, email: str) -> str:
        return create_purpose_token(user_id, "password_reset", expires_minutes=15, extra={"email": email})

    def create_email_verification_token(self, user_id: str, email: str) -> str:
        return create_purpose_token(user_id, "email_verify", expires_minutes=60 * 24, extra={"email": email})

    async def create_email_verification_code(self, user_id: str, expires_minutes: int = 30) -> str:
        """Generate a single-use 6-digit verification code and store only its hash + expiry."""
        code = f"{secrets.randbelow(1_000_000):06d}"
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=expires_minutes)
        await self.user_repo.update(
            user_id,
            {
                "email_verify_code_hash": hash_token(code),
                "email_verify_code_expires_at": expires_at,
                "email_verify_attempts": 0,
            },
        )
        return code

    async def verify_email_code(self, email: str, code: str) -> Optional[UserInDB]:
        user = await self.user_repo.get_by_email(email)
        if not user or getattr(user, "status", "Active") != "Active":
            return None
        code_clean = (code or "").strip()
        stored_hash = getattr(user, "email_verify_code_hash", None)
        expires_at = _as_aware_utc(getattr(user, "email_verify_code_expires_at", None))
        attempts = int(getattr(user, "email_verify_attempts", 0) or 0)
        if not stored_hash or not code_clean or not expires_at or expires_at <= datetime.now(timezone.utc) or attempts >= 5:
            return None
        if not hmac.compare_digest(hash_token(code_clean), stored_hash):
            new_attempts = attempts + 1
            upd: Dict[str, Any] = {"email_verify_attempts": new_attempts}
            if new_attempts >= 5:
                upd["email_verify_code_hash"] = None
                upd["email_verify_code_expires_at"] = None
            await self.user_repo.update(user.id, upd)
            return None
        return await self.user_repo.update(
            user.id,
            {
                "is_verified": True,
                "email_verify_code_hash": None,
                "email_verify_code_expires_at": None,
                "email_verify_attempts": 0,
            },
        )

    async def verify_email_token(self, token: str) -> Optional[UserInDB]:
        if await self.is_token_revoked(token):
            return None
        try:
            payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
            if payload.get("type") != "email_verify":
                return None
            user_id = payload.get("sub")
            if not user_id:
                return None
        except InvalidTokenError:
            return None

        user = await self.user_repo.get_by_id(user_id)
        if not user or getattr(user, "status", "Active") != "Active":
            return None
        await self.revoke_token(token)
        target_email = payload.get("email")
        upd: Dict[str, Any] = {
            "is_verified": True,
            "email_verify_code_hash": None,
            "email_verify_code_expires_at": None,
            "email_verify_attempts": 0,
        }
        if target_email and target_email != user.email:
            existing = await self.user_repo.get_by_email(target_email)
            if existing and existing.id != user.id:
                return None
            upd["email"] = target_email
        return await self.user_repo.update(user_id, upd)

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

        await self.user_repo.update(
            user_id,
            {"password": new_password, "failed_login_attempts": 0, "locked_until": None},
        )
        await self.revoke_token(token)
        await self.revoke_all_user_sessions(user_id)
        return True

    def verify_second_factor(self, user: UserInDB, code: str) -> bool:
        secret = getattr(user, "totp_secret", None)
        if secret and verify_totp_code(secret, code):
            return True
        backup_hashes = list(getattr(user, "totp_backup_codes", []) or [])
        norm = (code or "").replace("-", "").strip().upper()
        if norm and hash_token(norm) in backup_hashes:
            return True
        return False


auth_service = AuthService()
