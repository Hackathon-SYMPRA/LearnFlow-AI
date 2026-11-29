from app.models.subject import SubjectInDB
from app.repositories.subject import subject_repo
from app.services.crud_base import BaseCRUDService

subject_service = BaseCRUDService[SubjectInDB](subject_repo)
