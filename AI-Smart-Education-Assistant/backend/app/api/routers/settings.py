from fastapi import APIRouter, Depends
from app.api.deps import get_current_user
from app.models.settings import SettingsUpdate
from app.models.user import UserInDB
from app.schemas.response import SuccessResponse
from app.services.settings import settings_service

router = APIRouter()

@router.get("/", response_model=SuccessResponse)
async def get_settings(current_user: UserInDB = Depends(get_current_user)):
    settings_obj = await settings_service.get_or_create(current_user.id)
    return SuccessResponse(message="Settings retrieved", data=settings_obj.model_dump())

@router.patch("/", response_model=SuccessResponse)
@router.put("/", response_model=SuccessResponse)
async def update_settings(
    body: SettingsUpdate,
    current_user: UserInDB = Depends(get_current_user),
):
    update_data = body.model_dump(exclude_unset=True)
    updated = await settings_service.update_for_user(current_user.id, update_data)
    return SuccessResponse(message="Settings updated", data=updated.model_dump())
