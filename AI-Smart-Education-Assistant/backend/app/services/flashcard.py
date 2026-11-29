from app.models.flashcard import FlashcardInDB
from app.repositories.flashcard import flashcard_repo
from app.services.crud_base import BaseCRUDService

flashcard_service = BaseCRUDService[FlashcardInDB](flashcard_repo)
