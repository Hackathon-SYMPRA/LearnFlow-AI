from app.models.study_planner import StudyPlannerInDB
from app.repositories.study_planner import study_planner_repo
from app.services.crud_base import BaseCRUDService

study_planner_service = BaseCRUDService[StudyPlannerInDB](study_planner_repo)
