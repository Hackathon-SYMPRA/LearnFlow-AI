from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from typing import Optional
from app.api.deps import get_current_user
from app.models.user import UserInDB
from app.schemas.response import SuccessResponse
from app.services.notification import notification_service

router = APIRouter()

class NotificationCreateRequest(BaseModel):
    title: str
    message: str
    category: str = "system"
    action_url: Optional[str] = None

@router.get("/", response_model=SuccessResponse)
async def list_notifications(current_user: UserInDB = Depends(get_current_user)):
    items = await notification_service.list_for_user(current_user.id)
    return SuccessResponse(
        message="Notifications retrieved successfully",
        data=[item.model_dump() for item in items],
    )

@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_notification(
    body: NotificationCreateRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    item = await notification_service.create(
        current_user.id, body.title, body.message, body.category, body.action_url
    )
    return SuccessResponse(message="Notification created", data=item.model_dump())

@router.get("/unread-count", response_model=SuccessResponse)
async def unread_count(current_user: UserInDB = Depends(get_current_user)):
    count = await notification_service.unread_count(current_user.id)
    return SuccessResponse(message="Unread count retrieved", data={"unread_count": count})

@router.post("/read-all", response_model=SuccessResponse)
async def mark_all_read(current_user: UserInDB = Depends(get_current_user)):
    modified = await notification_service.mark_all_read(current_user.id)
    return SuccessResponse(message="All notifications marked as read", data={"modified": modified})

@router.patch("/{id}/read", response_model=SuccessResponse)
async def mark_read(id: str, current_user: UserInDB = Depends(get_current_user)):
    updated = await notification_service.mark_read(id, current_user.id)
    if not updated:
        raise HTTPException(status_code=404, detail="Notification not found")
    return SuccessResponse(message="Notification marked as read", data=updated.model_dump())

@router.delete("/{id}", response_model=SuccessResponse)
async def delete_notification(id: str, current_user: UserInDB = Depends(get_current_user)):
    success = await notification_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Notification not found")
    return SuccessResponse(message="Notification deleted")

@router.delete("/", response_model=SuccessResponse)
async def clear_notifications(current_user: UserInDB = Depends(get_current_user)):
    deleted = await notification_service.clear_all(current_user.id)
    return SuccessResponse(message="Notifications cleared", data={"deleted": deleted})
