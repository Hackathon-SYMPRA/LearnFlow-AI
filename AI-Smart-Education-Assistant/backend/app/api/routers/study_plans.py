from datetime import date as date_cls, datetime, timedelta, timezone
import json
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import APIRouter, Depends, HTTPException, Header, Query, status
from pydantic import BaseModel, Field
from starlette.requests import Request

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.core.llm_safety import load_user_ai_preferences
from app.db.mongodb import get_database
from app.models.study_planner import StudyPlannerBase
from app.models.user import UserInDB
from app.repositories.settings import settings_repo
from app.schemas.response import SuccessResponse
from app.services.activity_service import is_task_completed, local_date_str, record_activity_event
from app.services.ai.generator import ai_generator
from app.services.notification import notification_service
from app.services.study_planner import study_planner_service

router = APIRouter()


class StudyPlannerUpdate(BaseModel):
    exam_date: Optional[str] = None
    daily_hours: Optional[float] = Field(None, ge=0.5, le=24.0)
    study_schedule: Optional[List[dict]] = None
    progress: Optional[int] = Field(None, ge=0, le=100)
    completion_status: Optional[str] = None
    tz_offset_minutes: Optional[int] = Field(None, ge=-840, le=840)


class PlannerGenerateRequest(BaseModel):
    topics: str = Field(..., min_length=1, max_length=1000)
    days: int = Field(7, ge=1, le=90)
    hours_per_day: Optional[float] = Field(None, ge=0.5, le=24.0)
    exam_date: Optional[str] = None
    save: bool = False
    tz_offset_minutes: int = Field(0, ge=-840, le=840)


class ReminderSyncRequest(BaseModel):
    tz_offset_minutes: int = Field(0, ge=-840, le=840)


def _local_today(tz_offset_minutes: int = 0) -> date_cls:
    utc_now = datetime.now(timezone.utc)
    local_now = utc_now - timedelta(minutes=int(tz_offset_minutes or 0))
    return local_now.date()


def _parse_ymd(val: Any, field_name: str = "date") -> date_cls:
    s = str(val or "").strip().split("T")[0]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid {field_name}: '{val}'. Expected YYYY-MM-DD.")


def _parse_hhmm(val: Any, default_minutes: int = 540) -> int:
    s = str(val or "").strip()
    if not s:
        return default_minutes
    m = re.match(r"^(\d{1,2}):(\d{2})", s)
    if not m:
        raise HTTPException(status_code=422, detail=f"Invalid time format: '{val}'. Expected HH:MM.")
    hh, mm = int(m.group(1)), int(m.group(2))
    if hh < 0 or hh > 23 or mm < 0 or mm > 59:
        raise HTTPException(status_code=422, detail=f"Time out of range: '{val}'.")
    return hh * 60 + mm


def _format_hhmm(total_minutes: int) -> str:
    clamped = max(0, min(23 * 60 + 59, int(total_minutes)))
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


def _build_scheduled_at_iso(ymd: str, hhmm: str, tz_offset_minutes: int) -> str:
    d = datetime.strptime(ymd, "%Y-%m-%d").date()
    t_min = _parse_hhmm(hhmm)
    local_dt = datetime(d.year, d.month, d.day, t_min // 60, t_min % 60, tzinfo=timezone.utc)
    utc_dt = local_dt + timedelta(minutes=int(tz_offset_minutes or 0))
    return utc_dt.isoformat()


def _normalize_task_dict(
    raw: Dict[str, Any],
    *,
    tz_offset_minutes: int = 0,
    existing_ids: Optional[set[str]] = None,
    existing_completed_ids: Optional[set[str]] = None,
) -> Tuple[Dict[str, Any], int, int]:
    if not isinstance(raw, dict):
        raise HTTPException(status_code=422, detail="Each task must be an object.")

    title = str(raw.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail="Task title is required.")

    tid = str(raw.get("id") or uuid.uuid4())
    is_new_or_pending_edit = not existing_ids or tid not in existing_ids
    completed_bool = is_task_completed(raw)
    status_str = "completed" if completed_bool else "pending"

    ymd_raw = raw.get("date") or raw.get("task_date") or _local_today(tz_offset_minutes).isoformat()
    task_day = _parse_ymd(ymd_raw, "task date")
    today_local = _local_today(tz_offset_minutes)

    # Reject past dates on newly created tasks (preserve already-completed/historical items)
    if is_new_or_pending_edit and not completed_bool and task_day < today_local:
        raise HTTPException(
            status_code=422,
            detail=f"Task '{title}' date ({task_day.isoformat()}) cannot be in the past.",
        )

    deadline_str: Optional[str] = None
    if raw.get("deadline"):
        dl_day = _parse_ymd(raw.get("deadline"), "deadline")
        if is_new_or_pending_edit and not completed_bool and dl_day < today_local:
            raise HTTPException(
                status_code=422,
                detail=f"Task '{title}' deadline ({dl_day.isoformat()}) cannot be in the past.",
            )
        if dl_day < task_day:
            raise HTTPException(
                status_code=422,
                detail=f"Task '{title}' deadline cannot be earlier than its scheduled date.",
            )
        deadline_str = dl_day.isoformat()

    start_raw = raw.get("start_time") or raw.get("time") or "09:00"
    start_min = _parse_hhmm(start_raw, 540)

    dur_raw = raw.get("duration_minutes") if raw.get("duration_minutes") is not None else raw.get("duration")
    if raw.get("end_time"):
        end_min = _parse_hhmm(raw.get("end_time"))
        if end_min <= start_min:
            raise HTTPException(
                status_code=422,
                detail=f"Task '{title}' end time must be after start time.",
            )
        duration_mins = end_min - start_min
    else:
        try:
            duration_mins = int(dur_raw if dur_raw is not None else 60)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"Invalid duration for task '{title}'.")
        if duration_mins < 5 or duration_mins > 720:
            raise HTTPException(status_code=422, detail="Task duration must be between 5 and 720 minutes.")
        end_min = min(23 * 60 + 59, start_min + duration_mins)

    start_hhmm = _format_hhmm(start_min)
    end_hhmm = _format_hhmm(end_min)
    ymd_iso = task_day.isoformat()
    task_tz = int(raw.get("tz_offset_minutes") if raw.get("tz_offset_minutes") is not None else tz_offset_minutes)

    priority = str(raw.get("priority") or "Medium").title()
    if priority not in ("High", "Medium", "Low"):
        priority = "Medium"

    completed_at = raw.get("completed_at")
    if completed_bool and not completed_at:
        completed_at = datetime.now(timezone.utc).isoformat()
    elif not completed_bool:
        completed_at = None

    normalized = {
        "id": tid,
        "title": title[:200],
        "description": str(raw.get("description") or "")[:2000],
        "subject": str(raw.get("subject") or "General").strip()[:120] or "General",
        "priority": priority,
        "date": ymd_iso,
        "task_date": ymd_iso,
        "deadline": deadline_str,
        "start_time": start_hhmm,
        "end_time": end_hhmm,
        "time": start_hhmm,
        "duration_minutes": duration_mins,
        "duration": duration_mins,
        "scheduled_at": _build_scheduled_at_iso(ymd_iso, start_hhmm, task_tz),
        "status": status_str,
        "completed": completed_bool,
        "completed_at": completed_at,
        "tz_offset_minutes": task_tz,
        "createdAt": raw.get("createdAt") or raw.get("created_at") or datetime.now(timezone.utc).isoformat(),
        "source": raw.get("source") or "manual",
    }
    return normalized, start_min, end_min


def _validate_and_normalize_schedule(
    raw_tasks: List[Dict[str, Any]],
    *,
    tz_offset_minutes: int = 0,
    existing_tasks: Optional[List[Dict[str, Any]]] = None,
    check_overlaps: bool = True,
) -> List[Dict[str, Any]]:
    existing_ids = {str(t.get("id")) for t in (existing_tasks or []) if isinstance(t, dict) and t.get("id")}
    normalized_list: List[Dict[str, Any]] = []
    intervals_by_day: Dict[str, List[Tuple[int, int, str]]] = {}

    for item in raw_tasks:
        norm, s_min, e_min = _normalize_task_dict(
            item,
            tz_offset_minutes=tz_offset_minutes,
            existing_ids=existing_ids,
        )
        normalized_list.append(norm)
        if check_overlaps and not norm["completed"]:
            day_key = norm["date"]
            for prev_s, prev_e, prev_title in intervals_by_day.get(day_key, []):
                if s_min < prev_e and e_min > prev_s:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Schedule conflict on {day_key}: '{norm['title']}' ({norm['start_time']}–{norm['end_time']}) overlaps with '{prev_title}' ({_format_hhmm(prev_s)}–{_format_hhmm(prev_e)}).",
                    )
            intervals_by_day.setdefault(day_key, []).append((s_min, e_min, norm["title"]))

    return normalized_list


def _compute_plan_progress(tasks: List[Dict[str, Any]]) -> Tuple[int, str]:
    if not tasks:
        return 0, "In Progress"
    done = sum(1 for t in tasks if is_task_completed(t))
    pct = round((done / len(tasks)) * 100)
    return pct, ("Completed" if pct == 100 else "In Progress")


@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_study_planner(
    request: Request,
    obj_in: StudyPlannerBase,
    idempotency_header: Optional[str] = Header(None, alias="Idempotency-Key"),
    current_user: UserInDB = Depends(get_current_user),
):
    idem_key = (obj_in.idempotency_key or idempotency_header or "").strip() or None
    if idem_key:
        col = study_planner_service.repo._get_collection()
        existing = await col.find_one({"user_id": current_user.id, "idempotency_key": idem_key})
        if existing:
            existing["id"] = str(existing.get("_id"))
            return SuccessResponse(message="Study Planner retrieved (idempotent)", data=existing)

    exam_day = _parse_ymd(obj_in.exam_date, "exam_date")
    if exam_day < _local_today(obj_in.tz_offset_minutes):
        raise HTTPException(status_code=422, detail="Exam date cannot be in the past.")

    norm_schedule = _validate_and_normalize_schedule(
        obj_in.study_schedule,
        tz_offset_minutes=obj_in.tz_offset_minutes,
        check_overlaps=True,
    )
    pct, comp_status = _compute_plan_progress(norm_schedule)

    clean_obj = StudyPlannerBase(
        user_id=current_user.id,
        exam_date=exam_day.isoformat(),
        daily_hours=obj_in.daily_hours,
        study_schedule=norm_schedule,
        progress=pct,
        completion_status=comp_status,
        tz_offset_minutes=obj_in.tz_offset_minutes,
        idempotency_key=idem_key,
    )
    obj = await study_planner_service.create(clean_obj, current_user.id)
    return SuccessResponse(message="Study Planner created successfully", data=obj.model_dump())


@router.get("/", response_model=SuccessResponse)
async def get_all_study_planners(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    sort_by: Optional[str] = Query(None, description="Field to sort by (e.g. created_at)"),
    order: Optional[int] = Query(-1, description="1 for ascending, -1 for descending"),
    current_user: UserInDB = Depends(get_current_user),
):
    sort = [(sort_by, order)] if sort_by else None
    objs = await study_planner_service.get_by_user(
        current_user.id, skip=skip, limit=limit, filters={}, sort=sort
    )
    return SuccessResponse(
        message="Study Planners retrieved successfully",
        data=[obj.model_dump() for obj in objs],
    )


@router.post("/generate", response_model=SuccessResponse)
@limiter.limit("10/minute")
async def generate_planner_endpoint(
    request: Request,
    req: PlannerGenerateRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    prefs = await load_user_ai_preferences(current_user.id)
    daily_goal = req.hours_per_day or float(getattr(current_user, "daily_study_goal", None) or 2.0)

    # Pull user's existing plans & weak subjects for smart scheduling without overlap
    existing_plans = await study_planner_service.get_by_user(current_user.id, limit=50)
    occupied: Dict[str, List[Tuple[int, int]]] = {}
    for p in existing_plans:
        for t in (p.study_schedule or []):
            if isinstance(t, dict) and not is_task_completed(t) and t.get("date"):
                d_key = str(t["date"])[:10]
                s_min = _parse_hhmm(t.get("start_time") or t.get("time") or "09:00")
                dur = int(t.get("duration_minutes") or t.get("duration") or 60)
                occupied.setdefault(d_key, []).append((s_min, s_min + dur))

    raw_response = await ai_generator.generate_study_plan(
        req.topics,
        req.days,
        daily_goal,
        prefs=prefs,
    )

    cleaned = re.sub(r"```(?:json)?\s*([\s\S]*?)\s*```", r"\1", raw_response).strip()
    try:
        parsed = json.loads(cleaned)
    except Exception:
        parsed = {"summary": raw_response, "tasks": []}

    raw_tasks = parsed.get("tasks") if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
    summary = parsed.get("summary", "") if isinstance(parsed, dict) else ""
    today_local = _local_today(req.tz_offset_minutes)

    structured_tasks: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_tasks or []):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        day_offset = max(0, min(req.days - 1, int(item.get("day_offset", idx % req.days) or 0)))
        task_day = today_local + timedelta(days=day_offset)
        day_str = task_day.isoformat()
        dur = max(15, min(240, int(item.get("duration_minutes") or item.get("duration") or 60)))

        # Find first non-overlapping slot starting from requested time (or 09:00)
        try:
            cand_start = _parse_hhmm(item.get("start_time") or "09:00")
        except HTTPException:
            cand_start = 540
        day_slots = occupied.get(day_str, [])
        while any(cand_start < ex_end and (cand_start + dur) > ex_start for ex_start, ex_end in day_slots):
            cand_start += 30
            if cand_start + dur > 22 * 60:
                task_day = task_day + timedelta(days=1)
                day_str = task_day.isoformat()
                day_slots = occupied.get(day_str, [])
                cand_start = 540

        cand_end = cand_start + dur
        occupied.setdefault(day_str, []).append((cand_start, cand_end))
        start_hhmm = _format_hhmm(cand_start)
        end_hhmm = _format_hhmm(cand_end)

        prio = str(item.get("priority") or "Medium").title()
        if prio not in ("High", "Medium", "Low"):
            prio = "Medium"

        structured_tasks.append(
            {
                "id": str(uuid.uuid4()),
                "title": title[:200],
                "description": str(item.get("description") or "")[:2000],
                "subject": str(item.get("subject") or "General")[:120],
                "priority": prio,
                "date": day_str,
                "task_date": day_str,
                "deadline": day_str,
                "start_time": start_hhmm,
                "end_time": end_hhmm,
                "time": start_hhmm,
                "duration_minutes": dur,
                "duration": dur,
                "scheduled_at": _build_scheduled_at_iso(day_str, start_hhmm, req.tz_offset_minutes),
                "status": "pending",
                "completed": False,
                "tz_offset_minutes": req.tz_offset_minutes,
                "source": "ai",
            }
        )

    saved_plan = None
    if req.save and structured_tasks:
        exam_day_str = req.exam_date or (today_local + timedelta(days=req.days)).isoformat()
        if existing_plans:
            target = existing_plans[0]
            merged = list(target.study_schedule or []) + structured_tasks
            pct, comp_status = _compute_plan_progress(merged)
            updated = await study_planner_service.update(
                target.id,
                current_user.id,
                {"study_schedule": merged, "progress": pct, "completion_status": comp_status, "daily_hours": daily_goal},
            )
            saved_plan = updated.model_dump() if updated else None
        else:
            pct, comp_status = _compute_plan_progress(structured_tasks)
            created = await study_planner_service.create(
                StudyPlannerBase(
                    user_id=current_user.id,
                    exam_date=exam_day_str,
                    daily_hours=daily_goal,
                    study_schedule=structured_tasks,
                    progress=pct,
                    completion_status=comp_status,
                    tz_offset_minutes=req.tz_offset_minutes,
                ),
                current_user.id,
            )
            saved_plan = created.model_dump()
        await record_activity_event(
            current_user.id,
            "study_plan_generated",
            metadata={"task_count": len(structured_tasks)},
            tz_offset_minutes=req.tz_offset_minutes,
        )

    return SuccessResponse(
        message="Study plan generated",
        data={
            "summary": summary,
            "tasks": structured_tasks,
            "daily_hours_used": daily_goal,
            "saved_plan": saved_plan,
        },
    )


@router.post("/reminders/sync", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def sync_study_reminders(
    request: Request,
    body: ReminderSyncRequest = ReminderSyncRequest(),
    current_user: UserInDB = Depends(get_current_user),
):
    """Create non-duplicate in-app study reminders for planner tasks due today or tomorrow."""
    user_settings_list = await settings_repo.get_by_user(current_user.id, limit=1)
    user_settings = user_settings_list[0] if user_settings_list else None
    if user_settings and getattr(user_settings, "study_reminders", True) is False:
        return SuccessResponse(message="Study reminders disabled", data={"created": 0})

    today = _local_today(body.tz_offset_minutes)
    tomorrow = today + timedelta(days=1)
    due_dates = {today.isoformat(), tomorrow.isoformat()}

    plans = await study_planner_service.get_by_user(current_user.id, limit=50)
    existing_notifs = await notification_service.list_for_user(current_user.id, limit=200)
    existing_keys = {f"{n.category}:{n.title}:{n.message}" for n in existing_notifs}

    created_count = 0
    for plan in plans:
        for t in (plan.study_schedule or []):
            if not isinstance(t, dict) or is_task_completed(t):
                continue
            t_date = str(t.get("date") or t.get("task_date") or "")[:10]
            if t_date in due_dates:
                start_t = t.get("start_time") or t.get("time") or "09:00"
                title = f"Study Reminder: {t.get('title', 'Scheduled Session')}"
                msg = f"Scheduled for {t_date} at {start_t} ({t.get('subject') or 'General'})."
                sig = f"planner:{title}:{msg}"
                if sig not in existing_keys:
                    await notification_service.create(
                        current_user.id,
                        title=title,
                        message=msg,
                        category="planner",
                        action_url="/planner",
                    )
                    existing_keys.add(sig)
                    created_count += 1

    return SuccessResponse(message="Study reminders synced", data={"created": created_count})


@router.get("/{id}", response_model=SuccessResponse)
async def get_study_planner(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await study_planner_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Study Planner not found")
    return SuccessResponse(message="Study Planner retrieved successfully", data=obj.model_dump())


@router.put("/{id}", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def update_study_planner(
    request: Request,
    id: str,
    update_in: StudyPlannerUpdate,
    current_user: UserInDB = Depends(get_current_user),
):
    existing = await study_planner_service.get_by_id(id, current_user.id)
    if not existing:
        raise HTTPException(status_code=404, detail="Study Planner not found")

    update_data = update_in.model_dump(exclude_unset=True)
    if not update_data:
        raise HTTPException(status_code=400, detail="No update fields supplied")

    tz_offset = int(
        update_data.get("tz_offset_minutes")
        if update_data.get("tz_offset_minutes") is not None
        else getattr(existing, "tz_offset_minutes", 0)
    )

    if "exam_date" in update_data and update_data["exam_date"] is not None:
        exam_day = _parse_ymd(update_data["exam_date"], "exam_date")
        if exam_day < _local_today(tz_offset):
            raise HTTPException(status_code=422, detail="Exam date cannot be in the past.")
        update_data["exam_date"] = exam_day.isoformat()

    prev_done = sum(1 for t in (existing.study_schedule or []) if is_task_completed(t))
    if "study_schedule" in update_data and update_data["study_schedule"] is not None:
        norm_schedule = _validate_and_normalize_schedule(
            update_data["study_schedule"],
            tz_offset_minutes=tz_offset,
            existing_tasks=existing.study_schedule,
            check_overlaps=True,
        )
        pct, comp_status = _compute_plan_progress(norm_schedule)
        update_data["study_schedule"] = norm_schedule
        update_data["progress"] = pct
        update_data["completion_status"] = comp_status

    updated_obj = await study_planner_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Study Planner not found or update failed")

    new_done = sum(1 for t in (updated_obj.study_schedule or []) if is_task_completed(t))
    if new_done > prev_done:
        await record_activity_event(
            current_user.id,
            "task_completed",
            resource_id=id,
            metadata={"completed_delta": new_done - prev_done},
            tz_offset_minutes=tz_offset,
        )

    return SuccessResponse(message="Study Planner updated successfully", data=updated_obj.model_dump())


@router.delete("/{id}", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def delete_study_planner(
    request: Request,
    id: str,
    current_user: UserInDB = Depends(get_current_user),
):
    success = await study_planner_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Study Planner not found or delete failed")
    return SuccessResponse(message="Study Planner deleted successfully")
