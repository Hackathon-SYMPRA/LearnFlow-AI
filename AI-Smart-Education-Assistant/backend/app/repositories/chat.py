from app.repositories.base import BaseRepository
from app.models.chat import ChatInDB, ChatMessageInDB

chat_repo = BaseRepository[ChatInDB](model=ChatInDB, collection_name="chats")
chat_message_repo = BaseRepository[ChatMessageInDB](model=ChatMessageInDB, collection_name="chat_messages")
