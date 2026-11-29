from app.models.analytics import AnalyticsInDB
from app.repositories.analytics import analytics_repo
from app.services.crud_base import BaseCRUDService

analytics_service = BaseCRUDService[AnalyticsInDB](analytics_repo)
