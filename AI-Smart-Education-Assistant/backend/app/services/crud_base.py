from typing import Any, Dict, Generic, List, Optional, TypeVar
from pydantic import BaseModel
from app.repositories.base import BaseRepository

ModelType = TypeVar("ModelType", bound=BaseModel)

class BaseCRUDService(Generic[ModelType]):
    def __init__(self, repo: BaseRepository[ModelType]):
        self.repo = repo

    async def create(self, obj_in: BaseModel, user_id: str) -> ModelType:
        return await self.repo.create(obj_in, user_id)

    async def get_by_id(self, obj_id: str, user_id: str) -> Optional[ModelType]:
        obj = await self.repo.get_by_id(obj_id)
        if obj and getattr(obj, "user_id", None) == user_id:
            return obj
        return None

    async def get_by_user(
        self,
        user_id: str,
        skip: int = 0,
        limit: int = 100,
        filters: Optional[Dict[str, Any]] = None,
        sort: Optional[List[tuple]] = None,
    ) -> List[ModelType]:
        return await self.repo.get_by_user(
            user_id, skip=skip, limit=limit, filters=filters, sort=sort
        )

    async def update(
        self, obj_id: str, user_id: str, update_data: Dict[str, Any]
    ) -> Optional[ModelType]:
        return await self.repo.update(obj_id, update_data, user_id=user_id)

    async def delete(self, obj_id: str, user_id: str) -> bool:
        return await self.repo.delete(obj_id, user_id=user_id)
