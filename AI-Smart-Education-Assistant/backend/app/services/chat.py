from app.models.chat import ChatInDB
from app.repositories.chat import chat_repo
from app.services.crud_base import BaseCRUDService

chat_service = BaseCRUDService[ChatInDB](chat_repo)
