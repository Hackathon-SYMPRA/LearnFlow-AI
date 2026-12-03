from typing import Any, Dict
from fastapi import APIRouter, Depends
from starlette.requests import Request
from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.models.settings import SettingsUpdate
from app.models.user import UserInDB
from app.repositories.user import user_repo
from app.schemas.response import SuccessResponse
from app.services.settings import settings_service

router = APIRouter()


@router.get("/", response_model=SuccessResponse)
async def get_settings(current_user: UserInDB = Depends(get_current_user)):
    settings_obj = await settings_service.get_or_create(current_user.id)
    return SuccessResponse(message="Settings retrieved", data=settings_obj.model_dump())


@router.patch("/", response_model=SuccessResponse)
@router.put("/", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def update_settings(
    request: Request,
    body: SettingsUpdate,
    current_user: UserInDB = Depends(get_current_user),
):
    update_data = body.model_dump(exclude_unset=True)
    updated = await settings_service.update_for_user(current_user.id, update_data)

    # Sync shared preferences back to user profile for Upload & Study Planner
    user_sync: Dict[str, Any] = {}
    if "default_subject" in update_data:
        user_sync["default_subject"] = update_data["default_subject"]
    if "daily_study_goal" in update_data and update_data["daily_study_goal"] is not None:
        raw_goal = str(update_data["daily_study_goal"])
        digits = "".join(ch for ch in raw_goal if ch.isdigit() or ch == ".")
        if digits:
            try:
                user_sync["daily_study_goal"] = max(0.5, min(24.0, float(digits)))
            except ValueError:
                pass
    if user_sync:
        try:
            await user_repo.update(current_user.id, user_sync)
        except Exception:
            pass

    return SuccessResponse(message="Settings updated", data=updated.model_dump())
