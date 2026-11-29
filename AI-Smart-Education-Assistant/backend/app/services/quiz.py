from app.models.quiz import QuizInDB
from app.repositories.quiz import quiz_repo
from app.services.crud_base import BaseCRUDService

quiz_service = BaseCRUDService[QuizInDB](quiz_repo)
