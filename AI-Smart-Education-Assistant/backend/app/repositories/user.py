from typing import Optional, Dict, Any
import re
from datetime import datetime, timezone
import uuid
from pymongo.errors import DuplicateKeyError
from app.db.mongodb import get_database
from app.models.user import UserInDB, UserCreate
from app.core.security import get_password_hash


class UserRepository:
    def __init__(self):
        self.collection_name = "users"

    def _get_collection(self):
        db = get_database()
        return db[self.collection_name]

    async def get_by_email(self, email: str) -> Optional[UserInDB]:
        if not email:
            return None
        collection = self._get_collection()
        normalized = email.strip().lower()
        user_dict = await collection.find_one({"email": normalized})
        if not user_dict:
            user_dict = await collection.find_one(
                {"email": {"$regex": f"^{re.escape(email.strip())}$", "$options": "i"}}
            )
        if user_dict:
            return UserInDB(**user_dict)
        return None

    async def get_by_id(self, user_id: str) -> Optional[UserInDB]:
        if not user_id:
            return None
        collection = self._get_collection()
        user_dict = await collection.find_one({"_id": user_id})
        if user_dict:
            return UserInDB(**user_dict)
        return None

    async def create(
        self,
        user_in: UserCreate,
        *,
        is_verified: bool = True,
        oauth_providers: Optional[Dict[str, str]] = None,
    ) -> UserInDB:
        collection = self._get_collection()
        now = datetime.now(timezone.utc)

        user_dict = {
            "_id": str(uuid.uuid4()),
            "email": str(user_in.email).strip().lower(),
            "full_name": user_in.full_name.strip(),
            "college": user_in.college,
            "course": user_in.course,
            "semester": user_in.semester,
            "avatar": user_in.avatar,
            "default_subject": user_in.default_subject,
            "daily_study_goal": user_in.daily_study_goal if user_in.daily_study_goal is not None else 4.0,
            "hashed_password": get_password_hash(user_in.password),
            "role": "Student",
            "status": "Active",
            "is_verified": bool(is_verified),
            "token_version": 1,
            "password_changed_at": now,
            "oauth_providers": dict(oauth_providers or {}),
            "totp_enabled": False,
            "totp_secret": None,
            "totp_backup_codes": [],
            "failed_login_attempts": 0,
            "locked_until": None,
            "created_at": now,
            "updated_at": now,
            "last_login": None,
        }
        try:
            await collection.insert_one(user_dict)
        except DuplicateKeyError as exc:
            raise ValueError("User with this email already exists") from exc
        return UserInDB(**user_dict)

    async def update(self, user_id: str, update_data: Dict[str, Any]) -> Optional[UserInDB]:
        collection = self._get_collection()
        safe_data = dict(update_data)
        safe_data.pop("_id", None)
        safe_data.pop("id", None)
        now = datetime.now(timezone.utc)

        if "email" in safe_data and safe_data["email"] is not None:
            safe_data["email"] = str(safe_data["email"]).strip().lower()
        safe_data["updated_at"] = now

        if "password" in safe_data:
            safe_data["hashed_password"] = get_password_hash(safe_data.pop("password"))
            safe_data["password_changed_at"] = now
            existing = await self.get_by_id(user_id)
            next_tv = (getattr(existing, "token_version", 1) if existing else 1) + 1
            safe_data["token_version"] = next_tv

        await collection.update_one({"_id": user_id}, {"$set": safe_data})
        return await self.get_by_id(user_id)


user_repo = UserRepository()
