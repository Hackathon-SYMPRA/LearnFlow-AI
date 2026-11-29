from typing import Dict, Any
from app.models.settings import SettingsBase, SettingsInDB
from app.repositories.settings import settings_repo

class SettingsService:
    async def get_or_create(self, user_id: str) -> SettingsInDB:
        existing = await settings_repo.get_by_user(user_id, limit=1)
        if existing:
            return existing[0]
        return await settings_repo.create(SettingsBase(user_id=user_id), user_id)

    async def update_for_user(self, user_id: str, update_data: Dict[str, Any]) -> SettingsInDB:
        current = await self.get_or_create(user_id)
        updated = await settings_repo.update(current.id, update_data, user_id=user_id)
        return updated or current

settings_service = SettingsService()
