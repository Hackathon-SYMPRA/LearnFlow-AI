from typing import List, Optional
from app.models.notification import NotificationCreate, NotificationInDB
from app.repositories.notification import notification_repo

class NotificationService:
    async def create(self, user_id: str, title: str, message: str, category: str = "system", action_url: Optional[str] = None) -> NotificationInDB:
        obj = NotificationCreate(
            user_id=user_id,
            title=title,
            message=message,
            category=category,
            is_read=False,
            action_url=action_url,
        )
        return await notification_repo.create(obj, user_id)

    async def list_for_user(self, user_id: str, limit: int = 100) -> List[NotificationInDB]:
        return await notification_repo.get_by_user(
            user_id, limit=limit, sort=[("created_at", -1)]
        )

    async def mark_read(self, notification_id: str, user_id: str) -> Optional[NotificationInDB]:
        return await notification_repo.update(notification_id, {"is_read": True}, user_id=user_id)

    async def mark_all_read(self, user_id: str) -> int:
        collection = notification_repo._get_collection()
        result = await collection.update_many(
            {"user_id": user_id, "is_read": False},
            {"$set": {"is_read": True}},
        )
        return result.modified_count

    async def delete(self, notification_id: str, user_id: str) -> bool:
        return await notification_repo.delete(notification_id, user_id=user_id)

    async def clear_all(self, user_id: str) -> int:
        collection = notification_repo._get_collection()
        result = await collection.delete_many({"user_id": user_id})
        return result.deleted_count

    async def unread_count(self, user_id: str) -> int:
        collection = notification_repo._get_collection()
        return await collection.count_documents({"user_id": user_id, "is_read": False})

notification_service = NotificationService()
