from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.db.mongodb import get_database
from app.models.analytics import AnalyticsBase
from app.models.user import UserInDB
from app.repositories.analytics import analytics_repo
from app.repositories.chat import chat_repo
from app.repositories.document import document_repo
from app.repositories.flashcard import flashcard_repo
from app.repositories.quiz import quiz_repo
from app.repositories.study_planner import study_planner_repo
from app.repositories.subject import subject_repo
from app.schemas.response import SuccessResponse
from app.services.activity_service import (
    _as_utc,
    compute_streaks,
    is_task_completed,
    local_date_str,
    record_activity_event,
    safe_aggregate_count,
    task_duration_minutes,
)
from app.services.analytics import analytics_service
from starlette.requests import Request

router = APIRouter()


class StudySessionLogRequest(BaseModel):
    duration_minutes: int = Field(..., ge=1, le=240)
    subject: Optional[str] = Field(None, max_length=120)
    idempotency_key: Optional[str] = Field(None, max_length=128)
    tz_offset_minutes: int = Field(0, ge=-840, le=840)


class AnalyticsUpdate(BaseModel):
    weak_topics: Optional[List[str]] = None
    strong_topics: Optional[List[str]] = None


@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_403_FORBIDDEN)
async def create_analytics(
    obj_in: AnalyticsBase,
    current_user: UserInDB = Depends(get_current_user),
):
    """Blocked direct metric creation: analytics metrics are derived strictly server-side (G3)."""
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Analytics metrics are computed automatically on the server and cannot be submitted directly.",
    )


@router.post("/study-session", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def log_study_session(
    request: Request,
    body: StudySessionLogRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    """Record a bounded verified study session event."""
    evt = await record_activity_event(
        current_user.id,
        "study_session",
        duration_minutes=body.duration_minutes,
        subject=body.subject,
        idempotency_key=body.idempotency_key,
        tz_offset_minutes=body.tz_offset_minutes,
    )
    return SuccessResponse(message="Study session logged", data=evt or {})


@router.get("/", response_model=SuccessResponse)
async def get_all_analytics(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    sort_by: Optional[str] = Query(None, description="Field to sort by (e.g. created_at)"),
    order: Optional[int] = Query(-1, description="1 for ascending, -1 for descending"),
    current_user: UserInDB = Depends(get_current_user),
):
    sort = [(sort_by, order)] if sort_by else None
    objs = await analytics_service.get_by_user(current_user.id, skip=skip, limit=limit, sort=sort)
    return SuccessResponse(
        message="Analytics retrieved successfully",
        data=[obj.model_dump() for obj in objs],
    )


async def _compute_user_analytics(user_id: str, days: int = 14, tz_offset_minutes: int = 0) -> Dict[str, Any]:
    db = get_database()
    uid = str(user_id)

    # Fetch user records (aggregation pipeline count check for scalability + structured docs for detail)
    docs_col = document_repo._get_collection()
    doc_agg = await safe_aggregate_count(
        docs_col,
        [
            {"$match": {"user_id": uid}},
            {"$group": {"_id": "$processing_status", "count": {"$sum": 1}}},
        ],
    )

    docs = await document_repo.get_by_user(uid, limit=1000)
    chats = await chat_repo.get_by_user(uid, limit=1000)
    quizzes = await quiz_repo.get_by_user(uid, limit=1000)
    flashcards = await flashcard_repo.get_by_user(uid, limit=1000)
    plans = await study_planner_repo.get_by_user(uid, limit=500)
    subjects = await subject_repo.get_by_user(uid, limit=200)

    notes_rows = await db["notes"].find({"user_id": uid}).to_list(length=500)
    mindmap_rows = await db["mindmaps"].find({"user_id": uid}).to_list(length=500)
    mock_rows = await db["mock_tests"].find({"user_id": uid}).to_list(length=500)
    events = await db["activity_events"].find({"user_id": uid}).to_list(length=2000)

    if doc_agg is not None:
        status_map = {r["_id"]: r["count"] for r in doc_agg}
        total_uploaded_docs = sum(status_map.values())
        completed_docs = [d for d in docs if getattr(d, "processing_status", "") == "Completed"]
        completed_doc_count = status_map.get("Completed", len(completed_docs))
    else:
        total_uploaded_docs = len(docs)
        completed_docs = [d for d in docs if getattr(d, "processing_status", "") == "Completed"]
        completed_doc_count = len(completed_docs)

    # Distinct documents actually studied across chats/quizzes/flashcards/notes/mindmaps/mock tests
    studied_doc_ids: set[str] = set()
    for c in chats:
        for did in (getattr(c, "document_ids", None) or []):
            if did:
                studied_doc_ids.add(str(did))
    for q in quizzes:
        for did in (getattr(q, "document_ids", None) or []):
            if did:
                studied_doc_ids.add(str(did))
    for fc in flashcards:
        if getattr(fc, "document_id", None):
            studied_doc_ids.add(str(fc.document_id))
    for r in notes_rows + mindmap_rows + mock_rows:
        if r.get("document_id"):
            studied_doc_ids.add(str(r["document_id"]))

    # Quiz accuracy across ALL submitted attempts (or top-level percentage when attempts list populated)
    attempt_scores: List[float] = []
    quiz_history: List[Dict[str, Any]] = []
    subject_quiz_scores: Dict[str, List[float]] = {}
    for q in quizzes:
        subj = getattr(q, "subject", None) or "General"
        attempts = getattr(q, "attempts", None) or []
        if attempts:
            for att in attempts:
                if isinstance(att, dict) and att.get("percentage") is not None:
                    pct = max(0.0, min(100.0, float(att["percentage"])))
                    attempt_scores.append(pct)
                    subject_quiz_scores.setdefault(subj, []).append(pct)
                    quiz_history.append(
                        {
                            "title": q.title,
                            "subject": subj,
                            "percentage": round(pct, 1),
                            "date": local_date_str(att.get("submitted_at") or q.created_at, tz_offset_minutes),
                        }
                    )
        elif getattr(q, "percentage", None) is not None:
            pct = max(0.0, min(100.0, float(q.percentage)))
            attempt_scores.append(pct)
            subject_quiz_scores.setdefault(subj, []).append(pct)
            quiz_history.append(
                {
                    "title": q.title,
                    "subject": subj,
                    "percentage": round(pct, 1),
                    "date": local_date_str(q.created_at, tz_offset_minutes),
                }
            )

    quiz_average = round(sum(attempt_scores) / len(attempt_scores), 1) if attempt_scores else 0.0

    # Flatten planner tasks across ALL study plans (supports both completed bool and status=="completed")
    all_tasks: List[Dict[str, Any]] = []
    for p in plans:
        for t in (p.study_schedule or []):
            if isinstance(t, dict):
                all_tasks.append(t)

    total_tasks = len(all_tasks)
    completed_tasks = [t for t in all_tasks if is_task_completed(t)]
    completed_task_minutes = sum(task_duration_minutes(t) for t in completed_tasks)
    event_study_minutes = sum(
        int(e.get("duration_minutes", 0) or 0)
        for e in events
        if e.get("event_type") == "study_session"
    )
    total_study_hours = round((completed_task_minutes + event_study_minutes) / 60.0, 1)

    total_messages = sum(len(c.messages or []) for c in chats)
    total_reviews = sum(int(getattr(fc, "review_count", 0) or 0) for fc in flashcards)
    now_utc = datetime.now(timezone.utc)
    due_flashcards = 0
    mastered_flashcards = 0
    difficult_flashcards = 0
    learning_flashcards = 0
    new_flashcards = 0
    for fc in flashcards:
        nrd = _as_utc(getattr(fc, "next_review_date", None))
        if nrd is None or nrd <= now_utc:
            due_flashcards += 1
        state = str(getattr(fc, "mastery_state", "new") or "new").lower()
        if state == "mastered":
            mastered_flashcards += 1
        elif state == "difficult":
            difficult_flashcards += 1
        elif state == "learning":
            learning_flashcards += 1
        else:
            new_flashcards += 1

    # Build day-by-day activity buckets & streak active dates
    today = (datetime.now(timezone.utc) - timedelta(minutes=int(tz_offset_minutes or 0))).date()
    start_day = today - timedelta(days=max(1, days) - 1)
    buckets: Dict[str, Dict[str, Any]] = {}
    for i in range(max(1, days)):
        d_str = (start_day + timedelta(days=i)).strftime("%Y-%m-%d")
        buckets[d_str] = {
            "date": d_str,
            "docs": 0,
            "chats": 0,
            "quizzes": 0,
            "cards": 0,
            "tasks": 0,
            "study_hours": 0.0,
        }

    active_dates: set[str] = set()

    def _mark(dt_val: Any, key: str, amt: float = 1.0):
        d_str = local_date_str(dt_val, tz_offset_minutes) if dt_val else None
        if not d_str:
            return
        active_dates.add(d_str)
        if d_str in buckets:
            buckets[d_str][key] += amt

    for d in completed_docs:
        _mark(getattr(d, "upload_date", None), "docs", 1)
    for c in chats:
        _mark(getattr(c, "updated_at", None) or getattr(c, "created_at", None), "chats", 1)
    for q in quizzes:
        attempts = getattr(q, "attempts", None) or []
        if attempts:
            for att in attempts:
                _mark(att.get("submitted_at") or q.created_at, "quizzes", 1)
        else:
            _mark(q.created_at, "quizzes", 1)
    for fc in flashcards:
        _mark(getattr(fc, "last_reviewed", None) or getattr(fc, "created_at", None), "cards", 1)
    for t in completed_tasks:
        d_val = t.get("completed_at") or t.get("date") or t.get("task_date") or t.get("scheduled_at")
        if d_val:
            d_str = str(d_val)[:10]
            active_dates.add(d_str)
            if d_str in buckets:
                buckets[d_str]["tasks"] += 1
                buckets[d_str]["study_hours"] = round(
                    buckets[d_str]["study_hours"] + (task_duration_minutes(t) / 60.0), 2
                )
    for r in notes_rows + mindmap_rows + mock_rows:
        d_str = local_date_str(r.get("created_at"), tz_offset_minutes)
        active_dates.add(d_str)
    for e in events:
        d_str = e.get("local_date") or local_date_str(e.get("created_at"), tz_offset_minutes)
        if d_str:
            active_dates.add(d_str)
            if e.get("event_type") == "study_session" and d_str in buckets:
                buckets[d_str]["study_hours"] = round(
                    buckets[d_str]["study_hours"] + (int(e.get("duration_minutes", 0) or 0) / 60.0), 2
                )

    streaks = compute_streaks(active_dates, tz_offset_minutes=tz_offset_minutes)

    xp = (
        (completed_doc_count * 20)
        + (len(attempt_scores) * 50)
        + (len(flashcards) * 10)
        + (total_reviews * 5)
        + (len(completed_tasks) * 25)
        + (len(chats) * 10)
        + (len(notes_rows) * 15)
        + (len(mindmap_rows) * 15)
        + (len(mock_rows) * 25)
    )
    level = max(1, (xp // 250) + 1)
    prev_level_xp = (level - 1) * 250
    next_level_xp = level * 250
    level_progress_pct = min(100, max(0, round(((xp - prev_level_xp) / 250) * 100)))

    # Real subject mastery stats (no fake document_count * 20 inflation)
    subject_stats: List[Dict[str, Any]] = []
    for s in subjects:
        s_name = s.subject_name
        scores = subject_quiz_scores.get(s_name, [])
        doc_cnt = sum(1 for d in completed_docs if (getattr(d, "subject", None) or "").lower() == s_name.lower()) or getattr(s, "document_count", 0)
        mastery = round(sum(scores) / len(scores), 1) if scores else 0.0
        subject_stats.append(
            {
                "id": s.id,
                "subject_name": s_name,
                "mastery_score": mastery,
                "has_quiz_data": len(scores) > 0,
                "quiz_count": len(scores),
                "document_count": doc_cnt,
            }
        )

    # Identify most recent learning activity for dynamic Resume Learning button
    candidates: List[tuple[datetime, Dict[str, Any]]] = []
    for t in [x for x in all_tasks if not is_task_completed(x)]:
        dt = _as_utc(t.get("updated_at") or t.get("created_at") or t.get("date")) or datetime.min.replace(tzinfo=timezone.utc)
        candidates.append((dt, {"type": "task", "title": t.get("title", "Study Task"), "route": "/planner"}))
    for c in chats[:5]:
        dt = _as_utc(getattr(c, "updated_at", None) or getattr(c, "created_at", None)) or datetime.min.replace(tzinfo=timezone.utc)
        candidates.append((dt, {"type": "chat", "title": c.title, "route": f"/chat/{c.id}", "resource_id": c.id}))
    for q in quizzes[:5]:
        if not (getattr(q, "attempts", None)):
            dt = _as_utc(getattr(q, "created_at", None)) or datetime.min.replace(tzinfo=timezone.utc)
            candidates.append((dt, {"type": "quiz", "title": q.title, "route": "/quiz", "resource_id": q.id}))
    for mt in mock_rows[:5]:
        if mt.get("status") != "completed":
            dt = _as_utc(mt.get("updated_at") or mt.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc)
            candidates.append((dt, {"type": "ai_teacher", "title": "Resume AI Teacher Exam", "route": f"/ai-teacher/{mt['_id']}", "resource_id": str(mt["_id"])}))
    for d in completed_docs[:5]:
        dt = _as_utc(getattr(d, "upload_date", None)) or datetime.min.replace(tzinfo=timezone.utc)
        candidates.append((dt, {"type": "document", "title": d.original_name, "route": "/library", "resource_id": d.id}))

    candidates.sort(key=lambda item: item[0], reverse=True)
    last_activity = candidates[0][1] if candidates else {"type": "upload", "title": "Upload Study Material", "route": "/upload"}

    return {
        "total_study_hours": total_study_hours,
        "total_chats": len(chats),
        "total_messages": total_messages,
        "total_documents": completed_doc_count,
        "uploaded_documents": total_uploaded_docs,
        "studied_documents": len(studied_doc_ids),
        "total_quizzes": len(attempt_scores) if attempt_scores else len(quizzes),
        "quizzes_generated": len(quizzes),
        "total_flashcards": len(flashcards),
        "total_flashcard_reviews": total_reviews,
        "due_flashcards": due_flashcards,
        "mastered_flashcards": mastered_flashcards,
        "difficult_flashcards": difficult_flashcards,
        "learning_flashcards": learning_flashcards,
        "new_flashcards": new_flashcards,
        "total_notes": len(notes_rows),
        "total_mindmaps": len(mindmap_rows),
        "total_mock_tests": len(mock_rows),
        "total_subjects": len(subjects),
        "total_tasks": total_tasks,
        "completed_tasks": len(completed_tasks),
        "quiz_average": quiz_average,
        "learning_streak": streaks["current_streak"],
        "longest_streak": streaks["longest_streak"],
        "xp": xp,
        "level": level,
        "prev_level_xp": prev_level_xp,
        "next_level_xp": next_level_xp,
        "level_progress_pct": level_progress_pct,
        "daily_series": list(buckets.values()),
        "quiz_history": quiz_history[-30:],
        "subject_stats": subject_stats,
        "last_activity": last_activity,
        "recent_quizzes": [q.model_dump() for q in quizzes[:10]],
        "subjects": [s.model_dump() for s in subjects],
    }


@router.get("/overview", response_model=SuccessResponse)
async def get_analytics_overview(
    days: int = Query(14, ge=1, le=365),
    tz_offset_minutes: int = Query(0, ge=-840, le=840),
    current_user: UserInDB = Depends(get_current_user),
):
    overview = await _compute_user_analytics(current_user.id, days=days, tz_offset_minutes=tz_offset_minutes)
    return SuccessResponse(message="Analytics overview retrieved successfully", data=overview)


@router.get("/timeseries", response_model=SuccessResponse)
async def get_analytics_timeseries(
    days: int = Query(30, ge=1, le=365),
    tz_offset_minutes: int = Query(0, ge=-840, le=840),
    current_user: UserInDB = Depends(get_current_user),
):
    overview = await _compute_user_analytics(current_user.id, days=days, tz_offset_minutes=tz_offset_minutes)
    return SuccessResponse(
        message="Analytics timeseries retrieved successfully",
        data={
            "daily_series": overview["daily_series"],
            "learning_streak": overview["learning_streak"],
            "longest_streak": overview["longest_streak"],
            "quiz_history": overview["quiz_history"],
            "subject_stats": overview["subject_stats"],
        },
    )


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
    current_user: UserInDB = Depends(get_current_user),
):
    update_data = update_in.model_dump(exclude_unset=True)
    updated_obj = await analytics_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Analytics not found or update failed")
    return SuccessResponse(message="Analytics updated successfully", data=updated_obj.model_dump())


@router.delete("/{id}", response_model=SuccessResponse)
async def delete_analytics(id: str, current_user: UserInDB = Depends(get_current_user)):
    deleted = await analytics_service.delete(id, current_user.id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Analytics not found or delete failed")
    return SuccessResponse(message="Analytics deleted successfully")
