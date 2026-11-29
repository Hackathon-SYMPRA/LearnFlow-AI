from fastapi import APIRouter, Depends, HTTPException, Query, status
from typing import Optional
from pydantic import BaseModel
from app.api.deps import get_current_user
from app.models.user import UserInDB
from app.schemas.response import SuccessResponse
from app.models.subject import SubjectBase
from app.services.subject import subject_service

router = APIRouter()

class SubjectUpdate(BaseModel):
    subject_name: Optional[str] = None
    subject_code: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None
    document_count: Optional[int] = None

@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_subject(
    obj_in: SubjectBase,
    current_user: UserInDB = Depends(get_current_user)
):
    obj = await subject_service.create(obj_in, current_user.id)
    return SuccessResponse(message="Subject created successfully", data=obj.model_dump())

@router.get("/", response_model=SuccessResponse)
async def get_all_subjects(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    sort_by: Optional[str] = Query(None, description="Field to sort by (e.g. created_date)"),
    order: Optional[int] = Query(-1, description="1 for ascending, -1 for descending"),
    current_user: UserInDB = Depends(get_current_user)
):
    filters = {}
    sort = [(sort_by, order)] if sort_by else None
    objs = await subject_service.get_by_user(current_user.id, skip=skip, limit=limit, filters=filters, sort=sort)
    return SuccessResponse(
        message="Subjects retrieved successfully",
        data=[obj.model_dump() for obj in objs]
    )

@router.get("/recent", response_model=SuccessResponse)
async def get_recent_subjects(
    limit: int = Query(5, ge=1, le=20),
    current_user: UserInDB = Depends(get_current_user)
):
    objs = await subject_service.get_by_user(
        current_user.id, skip=0, limit=limit, sort=[("created_date", -1)]
    )
    return SuccessResponse(
        message="Recent subjects retrieved successfully",
        data=[obj.model_dump() for obj in objs]
    )

@router.get("/{id}", response_model=SuccessResponse)
async def get_subject(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await subject_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Subject not found")
    return SuccessResponse(message="Subject retrieved successfully", data=obj.model_dump())

@router.put("/{id}", response_model=SuccessResponse)
@router.patch("/{id}", response_model=SuccessResponse)
async def update_subject(
    id: str,
    update_in: SubjectUpdate,
    current_user: UserInDB = Depends(get_current_user)
):
    update_data = update_in.model_dump(exclude_unset=True)
    updated_obj = await subject_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Subject not found or update failed")
    return SuccessResponse(message="Subject updated successfully", data=updated_obj.model_dump())

@router.delete("/{id}", response_model=SuccessResponse)
async def delete_subject(id: str, current_user: UserInDB = Depends(get_current_user)):
    success = await subject_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Subject not found or delete failed")
    return SuccessResponse(message="Subject deleted successfully")
