from fastapi import APIRouter, Depends, HTTPException, Query, status
from typing import List, Optional
from pydantic import BaseModel
from app.api.deps import get_current_user
from app.models.user import UserInDB
from app.schemas.response import SuccessResponse
from app.models.analytics import AnalyticsBase
from app.services.analytics import analytics_service
from app.repositories.chat import chat_repo
from app.repositories.document import document_repo
from app.repositories.quiz import quiz_repo
from app.repositories.flashcard import flashcard_repo
from app.repositories.study_planner import study_planner_repo
from app.repositories.subject import subject_repo

router = APIRouter()

class AnalyticsUpdate(BaseModel):
    total_study_hours: Optional[float] = None
    total_chats: Optional[int] = None
    quiz_average: Optional[float] = None
    weak_topics: Optional[List[str]] = None
    strong_topics: Optional[List[str]] = None
    learning_streak: Optional[int] = None

@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_analytics(
    obj_in: AnalyticsBase,
    current_user: UserInDB = Depends(get_current_user)
):
    obj = await analytics_service.create(obj_in, current_user.id)
    return SuccessResponse(message="Analytics created successfully", data=obj.model_dump())

@router.get("/", response_model=SuccessResponse)
async def get_all_analyticss(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    sort_by: Optional[str] = Query(None, description="Field to sort by (e.g. created_at)"),
    order: Optional[int] = Query(-1, description="1 for ascending, -1 for descending"),
    current_user: UserInDB = Depends(get_current_user)
):
    filters = {}
    sort = [(sort_by, order)] if sort_by else None
    objs = await analytics_service.get_by_user(current_user.id, skip=skip, limit=limit, filters=filters, sort=sort)
    return SuccessResponse(
        message="Analytics retrieved successfully",
        data=[obj.model_dump() for obj in objs]
    )

@router.get("/overview", response_model=SuccessResponse)
async def get_analytics_overview(current_user: UserInDB = Depends(get_current_user)):
    chats = await chat_repo.get_by_user(current_user.id, limit=500)
    docs = await document_repo.get_by_user(current_user.id, limit=500)
    quizzes = await quiz_repo.get_by_user(current_user.id, limit=500)
    flashcards = await flashcard_repo.get_by_user(current_user.id, limit=500)
    plans = await study_planner_repo.get_by_user(current_user.id, limit=100)
    subjects = await subject_repo.get_by_user(current_user.id, limit=100)
    stored = await analytics_service.get_by_user(current_user.id, limit=1)

    scored_quizzes = [q for q in quizzes if q.percentage is not None]
    quiz_average = round(
        sum(q.percentage for q in scored_quizzes) / len(scored_quizzes), 1
    ) if scored_quizzes else 0.0

    total_tasks = sum(len(p.study_schedule or []) for p in plans)
    completed_tasks = sum(
        sum(1 for t in (p.study_schedule or []) if t.get("completed"))
        for p in plans
    )
    planned_minutes = sum(
        sum(int(t.get("duration", 60) or 60) for t in (p.study_schedule or []) if t.get("completed"))
        for p in plans
    )
    total_study_hours = round(planned_minutes / 60.0, 1)
    if stored and stored[0].total_study_hours:
        total_study_hours = float(stored[0].total_study_hours)

    total_messages = sum(len(c.messages or []) for c in chats)
    xp = (len(docs) * 20) + (len(quizzes) * 50) + (len(flashcards) * 10) + (completed_tasks * 25) + (len(chats) * 10)

    overview = {
        "total_study_hours": total_study_hours,
        "total_chats": len(chats),
        "total_messages": total_messages,
        "total_documents": len(docs),
        "total_quizzes": len(quizzes),
        "total_flashcards": len(flashcards),
        "total_subjects": len(subjects),
        "total_tasks": total_tasks,
        "completed_tasks": completed_tasks,
        "quiz_average": quiz_average,
        "learning_streak": stored[0].learning_streak if stored else (1 if (chats or docs or quizzes) else 0),
        "xp": xp,
        "level": max(1, (xp // 250) + 1),
        "recent_quizzes": [q.model_dump() for q in quizzes[:10]],
        "subjects": [s.model_dump() for s in subjects],
    }
    return SuccessResponse(message="Analytics overview retrieved successfully", data=overview)

@router.get("/{id}", response_model=SuccessResponse)
async def get_analytics(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await analytics_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Analytics not found")
    return SuccessResponse(message="Analytics retrieved successfully", data=obj.model_dump())

@router.put("/{id}", response_model=SuccessResponse)
async def update_analytics(
    id: str,
    update_in: AnalyticsUpdate,
    current_user: UserInDB = Depends(get_current_user)
):
    update_data = update_in.model_dump(exclude_unset=True)
    updated_obj = await analytics_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Analytics not found or update failed")
    return SuccessResponse(message="Analytics updated successfully", data=updated_obj.model_dump())

@router.delete("/{id}", response_model=SuccessResponse)
async def delete_analytics(id: str, current_user: UserInDB = Depends(get_current_user)):
    success = await analytics_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Analytics not found or delete failed")
    return SuccessResponse(message="Analytics deleted successfully")
