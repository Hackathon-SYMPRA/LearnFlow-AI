from app.repositories.base import BaseRepository
from app.models.notification import NotificationInDB

notification_repo = BaseRepository[NotificationInDB](
    model=NotificationInDB, collection_name="notifications"
)
