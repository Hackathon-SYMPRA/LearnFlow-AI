from app.repositories.base import BaseRepository
from app.models.settings import SettingsInDB

settings_repo = BaseRepository[SettingsInDB](
    model=SettingsInDB, collection_name="settings"
)
