from datetime import datetime, timedelta, timezone
import json
import os
import re
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, model_validator

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.core.llm_safety import load_user_ai_preferences, strip_dangerous_html
from app.models.quiz import QuizBase, QuizInDB
from app.models.user import UserInDB
from app.repositories.document import document_repo
from app.repositories.note import note_repo
from app.schemas.response import SuccessResponse
from app.services.activity_service import record_activity_event
from app.services.ai.document_processor import document_processor
from app.services.ai.generator import ai_generator
from app.services.ai.rag_service import rag_service
from app.services.quiz import quiz_service

router = APIRouter()

_TYPE_TO_PROMPT = {
    "mcq": "MCQ",
    "true-false": "True/False",
    "true_false": "True/False",
    "fill-blanks": "Fill Blanks",
    "fill_blanks": "Fill Blanks",
    "short-answer": "Short Answer",
    "short_answer": "Short Answer",
}

_PROMPT_TO_UI = {
    "mcq": "mcq",
    "multiple choice": "mcq",
    "true/false": "true-false",
    "true-false": "true-false",
    "fill blanks": "fill-blanks",
    "fill in the blanks": "fill-blanks",
    "fill-blanks": "fill-blanks",
    "short answer": "short-answer",
    "short-answer": "short-answer",
}


def _normalize_qtype(raw: Optional[str]) -> str:
    key = str(raw or "mcq").strip().lower()
    return _PROMPT_TO_UI.get(key, "mcq")


def _as_utc(dt: Any) -> Optional[datetime]:
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(dt, datetime):
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return None


def _sanitize_quiz_for_client(quiz: QuizInDB, reveal_answers: bool = False) -> Dict[str, Any]:
    data = quiz.model_dump()
    now = datetime.now(timezone.utc)
    exp = _as_utc(quiz.expires_at)
    if quiz.exam_mode and exp:
        data["remaining_seconds"] = max(0, int((exp - now).total_seconds()))
    if not reveal_answers and not quiz.attempts and quiz.score is None:
        sanitized_qs = []
        for q in data.get("questions") or []:
            qc = dict(q)
            qc.pop("answer", None)
            qc.pop("correctAnswer", None)
            qc.pop("accepted_answers", None)
            qc.pop("explanation", None)
            sanitized_qs.append(qc)
        data["questions"] = sanitized_qs
    return data


class QuizUpdate(BaseModel):
    title: Optional[str] = None
    topic: Optional[str] = None
    difficulty: Optional[str] = None


class QuizDraftRequest(BaseModel):
    draft_answers: Dict[str, Any] = {}


class QuizAttemptRequest(BaseModel):
    answers: Dict[str, Any] = {}
    score: Optional[float] = Field(default=None, ge=0.0)
    percentage: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    duration: Optional[int] = Field(default=None, ge=0)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class QuizGenerateRequest(BaseModel):
    difficulty: str = "Medium"
    num_questions: int = Field(5, ge=1, le=50)
    document_ids: Optional[List[str]] = None
    note_id: Optional[str] = None
    subject: Optional[str] = None
    topic: Optional[str] = Field(default=None, max_length=200)
    title: Optional[str] = Field(default=None, max_length=200)
    questionTypes: Optional[List[str]] = None
    exam_mode: bool = False
    exam_duration: Optional[int] = Field(default=None, ge=1, le=240)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)

    @model_validator(mode="before")
    @classmethod
    def check_aliases(cls, values: Any) -> Any:
        if isinstance(values, dict):
            if "documentIds" in values and "document_ids" not in values:
                values["document_ids"] = values["documentIds"]
            if "questionCount" in values and "num_questions" not in values:
                values["num_questions"] = values["questionCount"]
            if "question_types" in values and "questionTypes" not in values:
                values["questionTypes"] = values["question_types"]
            if "examMode" in values and "exam_mode" not in values:
                values["exam_mode"] = values["examMode"]
            if "examDuration" in values and "exam_duration" not in values:
                values["exam_duration"] = values["examDuration"]
        return values


def clean_json_text(text: str) -> str:
    text = text.strip()
    if "```" in text:
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if match:
            return match.group(1).strip()
    return text


def _normalize_generated_questions(raw_list: List[Dict[str, Any]], req_types: List[str], default_topic: str) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []
    seen_q = set()
    allowed_set = {_normalize_qtype(t) for t in (req_types or ["mcq"])}

    for idx, q in enumerate(raw_list):
        if not isinstance(q, dict):
            continue
        q_text = strip_dangerous_html(str(q.get("question") or "")).strip()
        if not q_text:
            continue
        q_key = re.sub(r"\s+", " ", q_text.lower())
        if q_key in seen_q:
            continue
        seen_q.add(q_key)

        qtype = _normalize_qtype(q.get("question_type") or q.get("type") or (next(iter(allowed_set)) if len(allowed_set) == 1 else "mcq"))
        if allowed_set and qtype not in allowed_set:
            # Force compliance if LLM drifted
            qtype = next(iter(allowed_set))

        opts = q.get("options") if isinstance(q.get("options"), list) else []
        opts = [strip_dangerous_html(str(o)).strip() for o in opts if str(o).strip()]
        ans_raw = q.get("answer")
        if ans_raw is None:
            ans_raw = q.get("correctAnswer")
        ans_str = strip_dangerous_html(str(ans_raw if ans_raw is not None else "")).strip()

        if qtype == "mcq":
            while len(opts) < 4:
                opts.append(f"Option {len(opts) + 1}")
            opts = opts[:4]
            if not ans_str:
                ans_str = opts[0]
        elif qtype == "true-false":
            opts = ["True", "False"]
            if ans_str.lower() in ("true", "t", "1", "yes"):
                ans_str = "True"
            elif ans_str.lower() in ("false", "f", "0", "no"):
                ans_str = "False"
            else:
                ans_str = "True"
        else:
            opts = []
            if qtype == "fill-blanks" and "____" not in q_text:
                q_text = f"{q_text} ____"

        accepted = q.get("accepted_answers") if isinstance(q.get("accepted_answers"), list) else []
        accepted_clean = [strip_dangerous_html(str(a)).strip() for a in accepted if str(a).strip()]
        if ans_str and ans_str not in accepted_clean:
            accepted_clean.insert(0, ans_str)

        qid = str(q.get("id") or f"q-{idx + 1}")
        normalized.append(
            {
                "id": qid,
                "type": qtype,
                "question": q_text,
                "options": opts,
                "answer": ans_str,
                "accepted_answers": accepted_clean,
                "explanation": strip_dangerous_html(str(q.get("explanation") or "")).strip() or "Verified against study material.",
                "topic": strip_dangerous_html(str(q.get("topic") or default_topic)).strip()[:100],
            }
        )
    return normalized


@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_quiz(obj_in: QuizBase, current_user: UserInDB = Depends(get_current_user)):
    obj = await quiz_service.create(obj_in, current_user.id)
    return SuccessResponse(message="Quiz created successfully", data=_sanitize_quiz_for_client(obj, reveal_answers=False))


@router.get("/", response_model=SuccessResponse)
async def get_all_quizs(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    sort_by: Optional[str] = Query(None),
    order: Optional[int] = Query(-1),
    current_user: UserInDB = Depends(get_current_user),
):
    sort = [(sort_by, order)] if sort_by else [("created_date", -1)]
    objs = await quiz_service.get_by_user(current_user.id, skip=skip, limit=limit, filters={}, sort=sort)
    return SuccessResponse(
        message="Quizzes retrieved successfully",
        data=[_sanitize_quiz_for_client(obj, reveal_answers=bool(obj.attempts or obj.score is not None)) for obj in objs],
    )


@router.get("/{id}", response_model=SuccessResponse)
async def get_quiz(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await quiz_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Quiz not found")
    reveal = bool(obj.attempts or obj.score is not None)
    return SuccessResponse(message="Quiz retrieved successfully", data=_sanitize_quiz_for_client(obj, reveal_answers=reveal))


@router.put("/{id}", response_model=SuccessResponse)
async def update_quiz(id: str, update_in: QuizUpdate, current_user: UserInDB = Depends(get_current_user)):
    update_data = update_in.model_dump(exclude_unset=True)
    updated_obj = await quiz_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Quiz not found or update failed")
    return SuccessResponse(message="Quiz updated successfully", data=_sanitize_quiz_for_client(updated_obj))


@router.patch("/{id}/draft", response_model=SuccessResponse)
async def save_quiz_draft(id: str, payload: QuizDraftRequest, current_user: UserInDB = Depends(get_current_user)):
    updated = await quiz_service.update(id, current_user.id, {"draft_answers": payload.draft_answers})
    if not updated:
        raise HTTPException(status_code=404, detail="Quiz not found")
    return SuccessResponse(message="Draft saved", data={"saved": True})


@router.post("/{id}/start", response_model=SuccessResponse)
async def start_or_resume_quiz(id: str, current_user: UserInDB = Depends(get_current_user)):
    quiz = await quiz_service.get_by_id(id, current_user.id)
    if not quiz:
        raise HTTPException(status_code=404, detail="Quiz not found")
    now = datetime.now(timezone.utc)
    dur = quiz.exam_duration_seconds or max(60, len(quiz.questions or []) * 90)
    patch: Dict[str, Any] = {}
    if not quiz.started_at:
        patch["started_at"] = now
        if quiz.exam_mode:
            patch["expires_at"] = now + timedelta(seconds=dur)
    updated = await quiz_service.update(id, current_user.id, patch) if patch else quiz
    return SuccessResponse(message="Quiz ready", data=_sanitize_quiz_for_client(updated or quiz, reveal_answers=False))


async def _grade_question(q: Dict[str, Any], student_ans: Any, prefs: Dict[str, Any]) -> Dict[str, Any]:
    qtype = _normalize_qtype(q.get("type"))
    model_ans = str(q.get("answer") or "").strip()
    opts = q.get("options") or []

    if qtype == "mcq":
        # Accept option text OR integer index 0..3
        chosen_text = ""
        if isinstance(student_ans, int) and 0 <= student_ans < len(opts):
            chosen_text = str(opts[student_ans]).strip()
        elif student_ans is not None:
            s_str = str(student_ans).strip()
            if s_str.isdigit() and 0 <= int(s_str) < len(opts):
                chosen_text = str(opts[int(s_str)]).strip()
            else:
                chosen_text = s_str
        is_correct = bool(chosen_text) and chosen_text.lower() == model_ans.lower()
        return {"id": q["id"], "topic": q.get("topic") or "General", "type": qtype, "is_correct": is_correct, "points": 1.0 if is_correct else 0.0, "user_answer": chosen_text, "correct_answer": model_ans, "explanation": q.get("explanation") or ""}

    if qtype == "true-false":
        if isinstance(student_ans, bool):
            norm_u = "true" if student_ans else "false"
        else:
            norm_u = str(student_ans if student_ans is not None else "").strip().lower()
        norm_m = "true" if model_ans.lower() in ("true", "1", "yes") else "false"
        is_correct = norm_u in ("true", "false") and norm_u == norm_m
        return {"id": q["id"], "topic": q.get("topic") or "General", "type": qtype, "is_correct": is_correct, "points": 1.0 if is_correct else 0.0, "user_answer": norm_u.capitalize() if norm_u in ("true", "false") else "", "correct_answer": norm_m.capitalize(), "explanation": q.get("explanation") or ""}

    if qtype == "fill-blanks":
        user_str = " ".join(student_ans) if isinstance(student_ans, list) else str(student_ans or "")
        norm_u = re.sub(r"\s+", " ", user_str.strip().lower())
        valid_set = {re.sub(r"\s+", " ", str(a).strip().lower()) for a in (q.get("accepted_answers") or [model_ans]) if str(a).strip()}
        is_correct = bool(norm_u) and norm_u in valid_set
        return {"id": q["id"], "topic": q.get("topic") or "General", "type": qtype, "is_correct": is_correct, "points": 1.0 if is_correct else 0.0, "user_answer": user_str.strip(), "correct_answer": model_ans, "explanation": q.get("explanation") or ""}

    # Short Answer -> AI semantic grading (replaces naive length check!)
    ans_str = strip_dangerous_html(str(student_ans or "")).strip()
    if not ans_str:
        return {"id": q["id"], "topic": q.get("topic") or "General", "type": qtype, "is_correct": False, "points": 0.0, "feedback": "No answer provided.", "user_answer": "", "correct_answer": model_ans, "explanation": q.get("explanation") or ""}
    ev = await ai_generator.evaluate_short_answer(q.get("question", ""), model_ans, ans_str, prefs=prefs)
    return {"id": q["id"], "topic": q.get("topic") or "General", "type": qtype, "is_correct": bool(ev.get("is_correct")), "points": float(ev.get("score_fraction", 0.0)), "feedback": ev.get("feedback", ""), "user_answer": ans_str, "correct_answer": model_ans, "explanation": q.get("explanation") or ""}


@router.post("/{id}/attempts", response_model=SuccessResponse)
async def submit_quiz_attempt(
    id: str,
    attempt: QuizAttemptRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    quiz = await quiz_service.get_by_id(id, current_user.id)
    if not quiz:
        raise HTTPException(status_code=404, detail="Quiz not found")

    if attempt.idempotency_key:
        for prev_att in quiz.attempts or []:
            if prev_att.get("idempotency_key") == attempt.idempotency_key:
                data_out = _sanitize_quiz_for_client(quiz, reveal_answers=True)
                data_out["deduplicated"] = True
                return SuccessResponse(message="Attempt already recorded", data=data_out)

    now = datetime.now(timezone.utc)
    if quiz.exam_mode and quiz.expires_at:
        exp = _as_utc(quiz.expires_at)
        if exp and now > exp + timedelta(seconds=20):
            raise HTTPException(status_code=400, detail="Exam time limit expired.")

    prefs = await load_user_ai_preferences(current_user.id)
    qs = quiz.questions or []
    results: List[Dict[str, Any]] = []
    topic_stats: Dict[str, Dict[str, int]] = {}
    total_points = 0.0
    correct_count = 0

    for q in qs:
        qid = str(q.get("id"))
        ans_val = attempt.answers.get(qid)
        res = await _grade_question(q, ans_val, prefs)
        results.append(res)
        if res["is_correct"]:
            correct_count += 1
        total_points += float(res.get("points") or 0.0)
        t_name = str(res["topic"] or "General")
        topic_stats.setdefault(t_name, {"correct": 0, "total": 0})
        topic_stats[t_name]["total"] += 1
        if res["is_correct"]:
            topic_stats[t_name]["correct"] += 1

    server_pct = round((total_points / len(qs)) * 100, 1) if qs else 0.0
    server_score_int = round(server_pct)

    # Anti-tampering guard: reject obvious forged scores from API tampering!
    if attempt.score is not None and attempt.score > 0:
        if attempt.score > max(100, len(qs)):
            raise HTTPException(status_code=400, detail="Invalid score payload: client score tampering rejected")
        if abs(float(attempt.score) - float(server_score_int)) > 1.5 and abs(float(attempt.score) - float(correct_count)) > 1.5:
            raise HTTPException(status_code=400, detail="Client-supplied score does not match server grading")
    if attempt.percentage is not None and attempt.percentage > 0:
        if abs(float(attempt.percentage) - server_pct) > 1.5:
            raise HTTPException(status_code=400, detail="Client-supplied percentage does not match server grading")

    weak_topics = []
    strong_topics = []
    for t_name, st in topic_stats.items():
        pct_t = round((st["correct"] / st["total"]) * 100) if st["total"] else 0
        entry = {"topic": t_name, "score": pct_t}
        if pct_t < 60:
            weak_topics.append(entry)
        else:
            strong_topics.append(entry)

    elapsed_sec = attempt.duration
    if quiz.started_at:
        st_dt = _as_utc(quiz.started_at)
        if st_dt:
            elapsed_sec = max(1, int((now - st_dt).total_seconds()))

    attempts_list = list(quiz.attempts or [])
    attempts_list.append(
        {
            "idempotency_key": attempt.idempotency_key,
            "score": server_score_int,
            "percentage": server_pct,
            "correct_count": correct_count,
            "total_questions": len(qs),
            "duration": elapsed_sec,
            "answers": attempt.answers,
            "submitted_at": now.isoformat(),
        }
    )

    updated_obj = await quiz_service.update(
        id,
        current_user.id,
        {
            "answers": attempt.answers,
            "draft_answers": None,
            "question_results": results,
            "score": server_score_int,
            "percentage": server_pct,
            "duration": elapsed_sec,
            "attempts": attempts_list,
            "weak_topics": weak_topics,
            "strong_topics": strong_topics,
        },
    )
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Quiz not found")

    try:
        await record_activity_event(
            current_user.id,
            "quiz_completed",
            resource_id=id,
            subject=updated_obj.subject_id,
            metadata={"percentage": server_pct, "correct": correct_count},
        )
        from app.repositories.settings import settings_repo
        from app.services.notification import notification_service

        s_rows = await settings_repo.get_by_user(current_user.id, limit=1)
        if not s_rows or getattr(s_rows[0], "quiz_results", True) is not False:
            await notification_service.create(
                current_user.id,
                title=f"Quiz Graded: {updated_obj.title}",
                message=f"You scored {server_pct}% ({correct_count}/{len(qs)} correct).",
                category="quiz",
                action_url="/quiz",
            )
    except Exception:
        pass

    out = _sanitize_quiz_for_client(updated_obj, reveal_answers=True)
    out["correct_count"] = correct_count
    return SuccessResponse(message="Quiz graded and attempt saved", data=out)


@router.get("/{id}/attempts", response_model=SuccessResponse)
async def list_quiz_attempts(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await quiz_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Quiz not found")
    attempts_data = obj.attempts or (
        [{"score": obj.score, "percentage": obj.percentage, "duration": obj.duration, "answers": obj.answers}]
        if obj.score is not None
        else []
    )
    return SuccessResponse(message="Quiz attempts retrieved", data=attempts_data)


@router.delete("/{id}", response_model=SuccessResponse)
async def delete_quiz(id: str, current_user: UserInDB = Depends(get_current_user)):
    success = await quiz_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Quiz not found or delete failed")
    return SuccessResponse(message="Quiz deleted successfully")


@router.post("/generate", response_model=SuccessResponse)
@limiter.limit("15/minute")
async def generate_quiz_endpoint(
    request: Request,
    req: QuizGenerateRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    if req.idempotency_key:
        coll = quiz_service.repo._get_collection()
        existing = await coll.find_one({"user_id": current_user.id, "idempotency_key": req.idempotency_key})
        if existing:
            obj = QuizInDB(**existing)
            return SuccessResponse(
                message="Quiz retrieved",
                data={"quiz_id": obj.id, "questions": _sanitize_quiz_for_client(obj, False)["questions"], "deduplicated": True},
            )

    doc_ids = [d for d in (req.document_ids or []) if d]
    has_topic_or_sub = bool((req.topic or "").strip() or (req.subject or "").strip() or req.note_id)
    if not doc_ids and not has_topic_or_sub:
        raise HTTPException(status_code=422, detail="Provide at least one document, saved note, subject, or topic.")

    owned_doc_ids: List[str] = []
    context_chunks: List[Dict[str, Any]] = []
    doc_name = (req.topic or "").strip() or (req.subject or "").strip() or "Study Material"

    if req.note_id:
        note = await note_repo.get_by_id(req.note_id, user_id=current_user.id)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        doc_name = note.title
        context_chunks = [{"content": note.content[:10000], "metadata": {"note_id": note.id, "document_name": note.title}}]
    elif doc_ids:
        for did in doc_ids:
            doc = await document_repo.get_by_id(did)
            if not doc or doc.user_id != current_user.id:
                raise HTTPException(status_code=404, detail=f"Document {did} not found")
            proc_status = str(getattr(doc, "processing_status", "") or "").lower()
            if proc_status in {"pending", "processing", "failed"}:
                raise HTTPException(status_code=400, detail=f"Document {doc.original_name} is not ready (status: {doc.processing_status})")
            owned_doc_ids.append(did)
            if doc_name == "Study Material":
                doc_name = doc.original_name or doc.file_name or doc_name

        query_text = req.topic or "main concepts and topics"
        context_chunks = await rag_service.similarity_search_async(
            query_text,
            user_id=current_user.id,
            top_k=15,
            document_ids=owned_doc_ids,
        )
        if not context_chunks:
            for did in owned_doc_ids:
                doc = await document_repo.get_by_id(did)
                if doc and doc.storage_path and os.path.exists(doc.storage_path):
                    try:
                        extracted = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
                        if extracted and extracted.strip():
                            context_chunks.append({"content": extracted[:8000], "metadata": {"document_id": did, "document_name": doc.original_name}})
                    except Exception:
                        pass
        if not context_chunks:
            raise HTTPException(status_code=400, detail="Selected document(s) have no extractable text or indexed chunks yet.")
    else:
        clean_t = strip_dangerous_html(req.topic or req.subject or "General Studies")
        context_chunks = [{"content": f"Topic: {clean_t}. Subject: {req.subject or 'General'}. Generate rigorous conceptual quiz items.", "metadata": {"document_id": "topic"}}]

    prompt_types = [_TYPE_TO_PROMPT.get(str(t).lower(), "MCQ") for t in (req.questionTypes or ["mcq"])]
    prefs = await load_user_ai_preferences(current_user.id)
    raw_response = await ai_generator.generate_quiz(
        context_chunks,
        req.difficulty,
        req.num_questions,
        question_types=prompt_types,
        topic=req.topic,
        subject=req.subject,
        prefs=prefs,
    )

    cleaned = clean_json_text(raw_response)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            parsed = parsed.get("questions") or parsed.get("quiz") or []
    except Exception:
        raise HTTPException(status_code=502, detail="AI returned malformed quiz JSON. Please retry.")

    clean_topic = re.sub(r"[.][^.]+$", "", doc_name)
    clean_topic = re.sub(r"[-_]", " ", clean_topic).strip()
    norm_qs = _normalize_generated_questions(parsed if isinstance(parsed, list) else [], req.questionTypes or ["mcq"], clean_topic)
    if not norm_qs:
        raise HTTPException(status_code=502, detail="No valid quiz questions could be generated. Please retry.")

    now = datetime.now(timezone.utc)
    dur_secs = (req.exam_duration * 60) if req.exam_duration else max(90, len(norm_qs) * 90)
    quiz_record = QuizBase(
        user_id=current_user.id,
        subject_id=req.subject,
        title=strip_dangerous_html(req.title or clean_topic).strip()[:200],
        topic=req.topic or clean_topic,
        difficulty=req.difficulty,
        question_types=[_normalize_qtype(t) for t in (req.questionTypes or ["mcq"])],
        total_questions=len(norm_qs),
        questions=norm_qs,
        exam_mode=bool(req.exam_mode),
        exam_duration_seconds=dur_secs if req.exam_mode else None,
        started_at=now,
        expires_at=(now + timedelta(seconds=dur_secs)) if req.exam_mode else None,
        document_ids=owned_doc_ids,
        note_id=req.note_id,
        idempotency_key=req.idempotency_key,
    )
    saved_quiz = await quiz_service.create(quiz_record, current_user.id)
    sanitized = _sanitize_quiz_for_client(saved_quiz, reveal_answers=False)
    return SuccessResponse(
        message="Quiz generated",
        data={
            "quiz_id": saved_quiz.id,
            "questions": sanitized["questions"],
            "exam_mode": saved_quiz.exam_mode,
            "remaining_seconds": sanitized.get("remaining_seconds"),
            "expires_at": saved_quiz.expires_at.isoformat() if saved_quiz.expires_at else None,
        },
    )
