from datetime import datetime, timezone
import os
import re
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.core.llm_safety import load_user_ai_preferences, strip_dangerous_html
from app.models.mock_test import MockTestBase, MockTestInDB, MockTestItem
from app.models.user import UserInDB
from app.repositories.document import document_repo
from app.repositories.mock_test import mock_test_repo
from app.repositories.note import note_repo
from app.schemas.response import SuccessResponse
from app.services.activity_service import record_activity_event
from app.services.ai.document_processor import document_processor
from app.services.ai.generator import ai_generator
from app.services.ai.rag_service import rag_service

router = APIRouter()


class StartMockTestRequest(BaseModel):
    document_id: Optional[str] = None
    note_id: Optional[str] = None
    title: Optional[str] = Field(default=None, max_length=200)
    language: Optional[str] = Field(default=None, max_length=40)
    difficulty: str = Field(default="Medium", max_length=20)
    adaptive_difficulty: bool = True
    max_questions: int = Field(default=5, ge=1, le=20)


class SubmitMockAnswerRequest(BaseModel):
    user_answer: str = Field(..., min_length=1, max_length=4000)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    help_mode: Optional[str] = Field(default=None, pattern="^(explain|hint)$")

    @field_validator("user_answer")
    @classmethod
    def non_blank(cls, v: str) -> str:
        cleaned = strip_dangerous_html(v).strip()
        if not cleaned:
            raise ValueError("Answer cannot be empty or whitespace only")
        return cleaned


async def _load_source_chunks(
    user_id: str,
    document_id: Optional[str],
    note_id: Optional[str],
    query: str = "main concepts and topics",
) -> tuple[List[Dict[str, Any]], str]:
    if note_id:
        note = await note_repo.get_by_id(note_id, user_id=user_id)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        return [
            {"content": note.content[:10000], "metadata": {"note_id": note.id, "document_name": note.title}}
        ], note.title

    if not document_id:
        raise HTTPException(status_code=422, detail="Either document_id or note_id is required")

    doc = await document_repo.get_by_id(document_id)
    if not doc or doc.user_id != user_id:
        raise HTTPException(status_code=404, detail="Document not found")

    proc_status = str(getattr(doc, "processing_status", "") or "").lower()
    if proc_status in {"pending", "processing", "failed"}:
        raise HTTPException(
            status_code=400,
            detail=f"Document is not ready (status: {doc.processing_status}). Wait until processing completes.",
        )

    chunks = await rag_service.similarity_search_async(query, user_id, top_k=12, document_ids=[document_id])
    if not chunks and doc.storage_path and os.path.exists(doc.storage_path):
        try:
            extracted = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
            if extracted and extracted.strip():
                chunks = [{"content": extracted[:10000], "metadata": {"document_id": document_id, "document_name": doc.original_name}}]
        except Exception:
            pass
    if not chunks:
        raise HTTPException(status_code=400, detail="Selected document has no extractable text or indexed chunks yet.")

    return chunks, (doc.original_name or doc.file_name or "Document")


def _compute_exam_summary(items: List[Dict[str, Any]], max_questions: int) -> Dict[str, Any]:
    attempted = [it for it in items if it.get("verdict") != "Skipped"]
    correct = sum(1 for it in attempted if it.get("verdict") == "Correct")
    partial = sum(1 for it in attempted if it.get("verdict") == "Partial")
    incorrect = sum(1 for it in attempted if it.get("verdict") == "Incorrect")

    total_score = round(sum(float(it.get("score") or 0.0) for it in attempted), 1)
    max_total_score = round(sum(float(it.get("max_score") or 10.0) for it in attempted), 1)
    pct = round((total_score / max_total_score) * 100, 1) if max_total_score > 0 else 0.0

    if not attempted:
        perf = "Needs Practice"
    elif pct >= 80:
        perf = "Excellent"
    elif pct >= 60:
        perf = "Good"
    elif pct >= 40:
        perf = "Fair"
    else:
        perf = "Needs Practice"

    topic_scores: Dict[str, List[float]] = {}
    tips: List[str] = []
    for it in attempted:
        topic = str(it.get("topic") or "Core Concept").strip()
        topic_scores.setdefault(topic, []).append(float(it.get("score") or 0.0))
        tip = str(it.get("improvement_tip") or "").strip()
        if tip and tip not in tips and float(it.get("score") or 0.0) < 7.0:
            tips.append(tip)

    strong_topics = [t for t, vals in topic_scores.items() if (sum(vals) / len(vals)) >= 7.0]
    weak_topics = [t for t, vals in topic_scores.items() if (sum(vals) / len(vals)) < 7.0]

    return {
        "total_questions": max(len(items), max_questions) if items else 0,
        "attempted_questions": len(attempted),
        "correct_count": correct,
        "partial_count": partial,
        "incorrect_count": incorrect,
        "total_score": total_score,
        "max_total_score": max_total_score,
        "percentage": pct,
        "performance_level": perf,
        "strong_topics": strong_topics,
        "weak_topics": weak_topics,
        "recommendations": tips[:5] or (["Great mastery! Challenge yourself with Hard mode."] if pct >= 80 else ["Review missed concepts and retry incorrect topics."]),
    }


@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
async def start_mock_test(
    request: Request,
    payload: StartMockTestRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    chunks, source_title = await _load_source_chunks(current_user.id, payload.document_id, payload.note_id)
    prefs = await load_user_ai_preferences(current_user.id)
    eff_language = payload.language or prefs.get("preferred_language") or "English"
    difficulty = payload.difficulty if payload.difficulty in ("Easy", "Medium", "Hard") else "Medium"

    q1 = await ai_generator.generate_mock_test_question(
        chunks,
        language=eff_language,
        history=[],
        difficulty=difficulty,
        asked_questions=[],
        prefs=prefs,
    )
    clean_title = payload.title or f"Oral Mock Test: {re.sub(r'[.][^.]+$', '', source_title)[:80]}"
    base = MockTestBase(
        user_id=current_user.id,
        title=strip_dangerous_html(clean_title).strip()[:200],
        document_id=payload.document_id,
        note_id=payload.note_id,
        language=eff_language,
        difficulty=difficulty,
        adaptive_difficulty=payload.adaptive_difficulty,
        max_questions=payload.max_questions,
        status="Active",
        current_question=q1,
        asked_questions=[q1],
        items=[],
    )
    created = await mock_test_repo.create(base, user_id=current_user.id)
    return SuccessResponse(message="Mock test started", data=created.model_dump())


@router.get("/", response_model=SuccessResponse)
async def list_mock_tests(
    skip: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=200),
    status_filter: Optional[str] = Query(None, alias="status"),
    current_user: UserInDB = Depends(get_current_user),
):
    filters = {}
    if status_filter and status_filter.strip():
        filters["status"] = status_filter.strip()
    rows = await mock_test_repo.get_by_user(
        current_user.id,
        skip=0,
        limit=200,
        filters=filters,
        sort=[("updated_at", -1)],
    )
    return SuccessResponse(
        message="Mock tests retrieved successfully",
        data={"items": [r.model_dump() for r in rows[skip : skip + limit]], "total": len(rows)},
    )


@router.get("/{id}", response_model=SuccessResponse)
async def get_mock_test(id: str, current_user: UserInDB = Depends(get_current_user)):
    mt = await mock_test_repo.get_by_id(id, user_id=current_user.id)
    if not mt:
        raise HTTPException(status_code=404, detail="Mock test session not found")
    return SuccessResponse(message="Mock test retrieved", data=mt.model_dump())


@router.post("/{id}/answer", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def submit_mock_test_answer(
    request: Request,
    id: str,
    payload: SubmitMockAnswerRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    mt = await mock_test_repo.get_by_id(id, user_id=current_user.id)
    if not mt:
        raise HTTPException(status_code=404, detail="Mock test session not found")
    if mt.status == "Completed":
        raise HTTPException(status_code=400, detail="This mock test has already been completed.")

    items_list = [it.model_dump() for it in (mt.items or [])]
    if payload.idempotency_key:
        for it in items_list:
            if it.get("idempotency_key") == payload.idempotency_key:
                return SuccessResponse(
                    message="Answer already recorded",
                    data={"evaluation": it, "session": mt.model_dump(), "deduplicated": True},
                )

    chunks, _ = await _load_source_chunks(
        current_user.id,
        mt.document_id,
        mt.note_id,
        query=mt.current_question or payload.user_answer,
    )
    prefs = await load_user_ai_preferences(current_user.id)

    # Hint / Explain helper mode does not consume a graded answer slot
    if payload.help_mode in ("explain", "hint"):
        helper_prompt = (
            f"Give a concise conceptual explanation (without giving away a one-line quiz key) for: {mt.current_question}"
            if payload.help_mode == "explain"
            else f"Give a subtle helpful hint for answering: {mt.current_question}"
        )
        reply = await ai_generator.generate_teacher_response(
            helper_prompt,
            chunks,
            mode="Exam" if mt.difficulty == "Hard" else "Beginner",
            language=mt.language,
            prefs=prefs,
        )
        return SuccessResponse(
            message="Guidance generated",
            data={"help_mode": payload.help_mode, "help_text": reply, "session": mt.model_dump()},
        )

    current_q = mt.current_question or "Explain the core concept from your document."
    eval_data = await ai_generator.evaluate_mock_test_structured(
        question=current_q,
        user_answer=payload.user_answer,
        context_chunks=chunks,
        language=mt.language,
        difficulty=mt.difficulty,
        prefs=prefs,
    )

    now = datetime.now(timezone.utc)
    new_item = MockTestItem(
        index=len(items_list) + 1,
        question=current_q,
        difficulty=mt.difficulty,
        answer=payload.user_answer,
        verdict=eval_data["verdict"],
        score=eval_data["score"],
        max_score=eval_data["max_score"],
        topic=eval_data["topic"],
        rubric_notes=eval_data["rubric_notes"],
        missing_points=eval_data["missing_points"],
        model_answer=eval_data["model_answer"],
        improvement_tip=eval_data["improvement_tip"],
        idempotency_key=payload.idempotency_key,
        answered_at=now,
    ).model_dump()
    items_list.append(new_item)

    asked = list(mt.asked_questions or [])
    next_diff = eval_data.get("next_difficulty", mt.difficulty) if mt.adaptive_difficulty else mt.difficulty
    summary = _compute_exam_summary(items_list, len(items_list))
    is_finished = len(items_list) >= mt.max_questions

    patch: Dict[str, Any] = {
        "items": items_list,
        "difficulty": next_diff,
        **summary,
        "status": "Completed" if is_finished else "Active",
    }

    if is_finished:
        patch["current_question"] = None
        patch["completed_at"] = now
    else:
        history = []
        for it in items_list[-4:]:
            history.append({"role": "assistant", "content": it["question"]})
            history.append({"role": "user", "content": it.get("answer") or ""})
        next_q = await ai_generator.generate_mock_test_question(
            chunks,
            language=mt.language,
            history=history,
            difficulty=next_diff,
            asked_questions=asked,
            prefs=prefs,
        )
        asked.append(next_q)
        patch["current_question"] = next_q
        patch["asked_questions"] = asked

    updated = await mock_test_repo.update(id, patch, user_id=current_user.id)
    if is_finished:
        try:
            await record_activity_event(
                current_user.id,
                "mock_test_completed",
                resource_id=id,
                metadata={"percentage": summary["percentage"], "questions": len(items_list)},
            )
        except Exception:
            pass

    return SuccessResponse(
        message="Answer evaluated",
        data={
            "evaluation": new_item,
            "next_question": patch.get("current_question"),
            "completed": is_finished,
            "session": updated.model_dump() if updated else None,
        },
    )


@router.post("/{id}/next-question", response_model=SuccessResponse)
async def skip_to_next_question(id: str, current_user: UserInDB = Depends(get_current_user)):
    mt = await mock_test_repo.get_by_id(id, user_id=current_user.id)
    if not mt:
        raise HTTPException(status_code=404, detail="Mock test session not found")
    if mt.status == "Completed":
        raise HTTPException(status_code=400, detail="Mock test already completed")

    items_list = [it.model_dump() for it in (mt.items or [])]
    if mt.current_question:
        items_list.append(
            MockTestItem(
                index=len(items_list) + 1,
                question=mt.current_question,
                difficulty=mt.difficulty,
                answer="[Skipped]",
                verdict="Skipped",
                score=0.0,
                max_score=0.0,
                topic="Skipped",
            ).model_dump()
        )

    if len(items_list) >= mt.max_questions:
        return await finish_mock_test(id, current_user=current_user)

    chunks, _ = await _load_source_chunks(current_user.id, mt.document_id, mt.note_id)
    prefs = await load_user_ai_preferences(current_user.id)
    asked = list(mt.asked_questions or [])
    next_q = await ai_generator.generate_mock_test_question(
        chunks,
        language=mt.language,
        history=[],
        difficulty=mt.difficulty,
        asked_questions=asked,
        prefs=prefs,
    )
    asked.append(next_q)
    updated = await mock_test_repo.update(
        id,
        {"items": items_list, "current_question": next_q, "asked_questions": asked, "status": "Active"},
        user_id=current_user.id,
    )
    return SuccessResponse(
        message="Moved to next question",
        data={"next_question": next_q, "session": updated.model_dump() if updated else None},
    )


@router.post("/{id}/finish", response_model=SuccessResponse)
async def finish_mock_test(id: str, current_user: UserInDB = Depends(get_current_user)):
    mt = await mock_test_repo.get_by_id(id, user_id=current_user.id)
    if not mt:
        raise HTTPException(status_code=404, detail="Mock test session not found")
    items_list = [it.model_dump() for it in (mt.items or [])]
    summary = _compute_exam_summary(items_list, len(items_list))
    now = datetime.now(timezone.utc)
    updated = await mock_test_repo.update(
        id,
        {
            **summary,
            "status": "Completed",
            "current_question": None,
            "completed_at": now,
        },
        user_id=current_user.id,
    )
    try:
        await record_activity_event(
            current_user.id,
            "mock_test_completed",
            resource_id=id,
            metadata={"percentage": summary["percentage"]},
        )
    except Exception:
        pass
    return SuccessResponse(message="Mock test completed", data=updated.model_dump() if updated else None)


@router.patch("/{id}/interrupt", response_model=SuccessResponse)
async def interrupt_mock_test(id: str, current_user: UserInDB = Depends(get_current_user)):
    mt = await mock_test_repo.get_by_id(id, user_id=current_user.id)
    if not mt:
        raise HTTPException(status_code=404, detail="Mock test session not found")
    if mt.status == "Completed":
        return SuccessResponse(message="Mock test already completed", data=mt.model_dump())
    updated = await mock_test_repo.update(id, {"status": "Interrupted"}, user_id=current_user.id)
    return SuccessResponse(message="Mock test paused cleanly", data=updated.model_dump() if updated else None)


@router.delete("/{id}", response_model=SuccessResponse)
async def delete_mock_test(id: str, current_user: UserInDB = Depends(get_current_user)):
    ok = await mock_test_repo.delete(id, user_id=current_user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Mock test session not found")
    return SuccessResponse(message="Mock test deleted")
