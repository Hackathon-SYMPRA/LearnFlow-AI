from typing import TypeVar, Generic, Optional, List, Dict, Any, Type
from datetime import datetime, timezone
import uuid
from fastapi import HTTPException, status
from pydantic import BaseModel
from app.db.mongodb import get_database

ModelType = TypeVar("ModelType", bound=BaseModel)


class BaseRepository(Generic[ModelType]):
    def __init__(self, model: Type[ModelType], collection_name: str):
        self.model = model
        self.collection_name = collection_name

    def _get_collection(self):
        db = get_database()
        return db[self.collection_name]

    async def get_by_id(self, id: str, user_id: Optional[str] = None) -> Optional[ModelType]:
        collection = self._get_collection()
        query: Dict[str, Any] = {"_id": id}
        if user_id is not None:
            query["user_id"] = str(user_id)
        doc = await collection.find_one(query)
        if doc:
            return self.model(**doc)
        return None

    async def get_by_user(
        self,
        user_id: str,
        skip: int = 0,
        limit: int = 100,
        filters: Optional[Dict[str, Any]] = None,
        sort: Optional[List[tuple]] = None,
    ) -> List[ModelType]:
        if limit <= 0:
            return []
        collection = self._get_collection()
        query: Dict[str, Any] = {}
        if filters:
            safe_filters = dict(filters)
            safe_filters.pop("user_id", None)
            safe_filters.pop("_id", None)
            query.update(safe_filters)
        query["user_id"] = str(user_id)

        cursor = collection.find(query).skip(max(0, skip)).limit(limit)
        if sort:
            cursor = cursor.sort(sort)

        docs = await cursor.to_list(length=limit)
        return [self.model(**doc) for doc in docs]

    async def create(self, obj_in: BaseModel, user_id: str) -> ModelType:
        collection = self._get_collection()
        now = datetime.now(timezone.utc)

        obj_dict = obj_in.model_dump()
        obj_dict.pop("id", None)
        obj_dict.pop("_id", None)
        obj_dict["_id"] = str(uuid.uuid4())
        obj_dict["user_id"] = str(user_id)

        model_fields = getattr(self.model, "model_fields", {})
        if "created_at" in model_fields and obj_dict.get("created_at") is None:
            obj_dict["created_at"] = now
        if "updated_at" in model_fields and obj_dict.get("updated_at") is None:
            obj_dict["updated_at"] = now
        if "created_date" in model_fields and obj_dict.get("created_date") is None:
            obj_dict["created_date"] = now
        if "version" in model_fields and obj_dict.get("version") is None:
            obj_dict["version"] = 1

        await collection.insert_one(obj_dict)
        return self.model(**obj_dict)

    async def update(
        self,
        id: str,
        obj_in: Dict[str, Any],
        user_id: Optional[str] = None,
    ) -> Optional[ModelType]:
        collection = self._get_collection()

        update_data = dict(obj_in)
        expected_version = update_data.pop("expected_version", None)
        update_data.pop("_id", None)
        update_data.pop("id", None)
        update_data.pop("user_id", None)
        update_data.pop("version", None)

        if not update_data:
            return await self.get_by_id(id, user_id=user_id)

        model_fields = getattr(self.model, "model_fields", {})
        if "updated_at" in model_fields:
            update_data["updated_at"] = datetime.now(timezone.utc)

        query: Dict[str, Any] = {"_id": id}
        if user_id is not None:
            query["user_id"] = str(user_id)

        if expected_version is not None and "version" in model_fields:
            existing = await collection.find_one(query)
            if not existing:
                return None
            current_ver = existing.get("version", 1)
            if int(expected_version) != int(current_ver):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Record was modified in another session. Please refresh and retry.",
                )
            update_data["version"] = int(current_ver) + 1
        elif "version" in model_fields:
            existing = await collection.find_one(query)
            if existing is not None:
                update_data["version"] = int(existing.get("version", 1)) + 1

        result = await collection.update_one(query, {"$set": update_data})
        if user_id is not None and result.matched_count == 0:
            return None
        return await self.get_by_id(id, user_id=user_id)

    async def delete(self, id: str, user_id: Optional[str] = None) -> bool:
        collection = self._get_collection()
        query: Dict[str, Any] = {"_id": id}
        if user_id is not None:
            query["user_id"] = str(user_id)
        result = await collection.delete_one(query)
        return result.deleted_count > 0
