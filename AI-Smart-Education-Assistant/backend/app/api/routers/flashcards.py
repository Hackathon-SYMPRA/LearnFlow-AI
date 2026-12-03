import csv
import io
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.requests import Request

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.core.llm_safety import load_user_ai_preferences
from app.db.mongodb import get_database
from app.models.flashcard import FlashcardBase
from app.models.user import UserInDB
from app.repositories.document import document_repo
from app.schemas.response import SuccessResponse
from app.services.activity_service import _as_utc, record_activity_event
from app.services.ai.document_processor import document_processor
from app.services.ai.generator import ai_generator
from app.services.ai.rag_service import rag_service
from app.services.flashcard import flashcard_service

router = APIRouter()

ALLOWED_SORT_FIELDS = {
    "created_date",
    "created_at",
    "last_reviewed",
    "next_review_date",
    "difficulty",
    "deck_name",
    "mastery_state",
    "review_count",
}

_RATING_TO_QUALITY = {
    "again": 1,
    "need_to_review": 1,
    "need to review": 1,
    "hard": 2,
    "good": 4,
    "easy": 5,
    "known": 5,
}


def _normalize_question(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", (text or "").lower())).strip()


def _serialize_card(card: Any, now: Optional[datetime] = None) -> Dict[str, Any]:
    now_utc = now or datetime.now(timezone.utc)
    d = card.model_dump() if hasattr(card, "model_dump") else dict(card)
    card_id = str(d.get("id") or d.get("_id") or "")
    d["id"] = card_id
    d["front"] = d.get("question", "")
    d["back"] = d.get("answer", "")
    nrd = _as_utc(d.get("next_review_date"))
    d["is_due"] = nrd is None or nrd <= now_utc
    if not d.get("deck_name"):
        d["deck_name"] = "General Deck"
    if not d.get("mastery_state"):
        d["mastery_state"] = "new"
    return d


def _compute_sm2(card: Any, quality: int, now: datetime) -> Dict[str, Any]:
    prev_reps = int(getattr(card, "repetitions", 0) or 0)
    prev_interval = int(getattr(card, "interval_days", 0) or 0)
    prev_ef = float(getattr(card, "ease_factor", 2.5) or 2.5)

    if quality < 3:
        new_reps = 0
        new_interval = 0 if quality <= 1 else 1
        delta_ef = -0.2 if quality <= 1 else -0.14
        new_ef = max(1.3, round(prev_ef + delta_ef, 2))
        next_review = now if quality <= 1 else now + timedelta(days=1)
        mastery_state = "difficult"
    else:
        if prev_reps == 0:
            new_interval = 1
        elif prev_reps == 1:
            new_interval = 6
        else:
            new_interval = max(1, round(prev_interval * prev_ef))
        new_reps = prev_reps + 1
        new_ef = max(
            1.3,
            round(prev_ef + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)), 2),
        )
        next_review = now + timedelta(days=new_interval)
        if new_reps >= 3 and new_interval >= 10:
            mastery_state = "mastered"
        else:
            mastery_state = "learning"

    rating_label = (
        "Again"
        if quality <= 1
        else ("Hard" if quality == 2 else ("Good" if quality <= 4 else "Easy"))
    )
    return {
        "repetitions": new_reps,
        "interval_days": new_interval,
        "ease_factor": new_ef,
        "next_review_date": next_review,
        "mastery_state": mastery_state,
        "last_quality": quality,
        "last_rating": rating_label,
        "review_count": int(getattr(card, "review_count", 0) or 0) + 1,
        "last_reviewed": now,
    }


def _safe_csv_cell(val: Any) -> str:
    s = str(val or "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


class FlashcardUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: Optional[str] = None
    subject: Optional[str] = Field(None, max_length=120)
    topic: Optional[str] = Field(None, max_length=200)
    deck_name: Optional[str] = Field(None, min_length=1, max_length=120)
    question: Optional[str] = Field(None, min_length=1, max_length=2000)
    answer: Optional[str] = Field(None, min_length=1, max_length=4000)
    difficulty: Optional[str] = None
    is_bookmarked: Optional[bool] = None


class FlashcardReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quality: Optional[int] = Field(None, ge=0, le=5)
    rating: Optional[str] = None


class FlashcardDeckRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    old_name: str = Field(..., min_length=1, max_length=120)
    new_name: str = Field(..., min_length=1, max_length=120)


class FlashcardGenerateRequest(BaseModel):
    num_flashcards: int = Field(6, ge=1, le=50)
    document_ids: Optional[List[str]] = None
    note_id: Optional[str] = None
    topic: Optional[str] = Field(None, max_length=200)
    chapter: Optional[str] = Field(None, max_length=200)
    subject: Optional[str] = Field(None, max_length=120)
    subject_id: Optional[str] = None
    deck_name: Optional[str] = Field(None, max_length=120)
    difficulty: str = "Medium"
    language: Optional[str] = None
    idempotency_key: Optional[str] = Field(None, max_length=128)

    @model_validator(mode="before")
    @classmethod
    def check_aliases(cls, values: Any) -> Any:
        if isinstance(values, dict):
            if "documentIds" in values and "document_ids" not in values:
                values["document_ids"] = values["documentIds"]
            if "document_id" in values and "document_ids" not in values and values.get("document_id"):
                values["document_ids"] = [values["document_id"]]
            if "count" in values and "num_flashcards" not in values:
                values["num_flashcards"] = values["count"]
        return values


def clean_json_text(text: str) -> str:
    text = text.strip()
    if "```" in text:
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if match:
            return match.group(1).strip()
    return text


async def _gather_context_for_docs(
    doc_ids: List[str],
    user_id: str,
    query_text: str,
    top_k: int = 18,
) -> List[Dict[str, Any]]:
    chunks = await rag_service.similarity_search_async(
        query_text,
        user_id,
        top_k=top_k,
        document_ids=doc_ids or None,
    )
    if chunks:
        return chunks

    fallback_chunks: List[Dict[str, Any]] = []
    for did in doc_ids:
        doc = await document_repo.get_by_id(did)
        if doc and doc.user_id == user_id and doc.storage_path and os.path.exists(doc.storage_path):
            try:
                extracted_text = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
                if extracted_text and extracted_text.strip():
                    fallback_chunks.append(
                        {
                            "content": extracted_text[:8000],
                            "metadata": {
                                "document_id": did,
                                "document_name": doc.original_name or doc.file_name,
                            },
                        }
                    )
            except Exception:
                pass
    return fallback_chunks


@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_flashcard(
    obj_in: FlashcardBase,
    current_user: UserInDB = Depends(get_current_user),
):
    clean_obj = FlashcardBase(
        user_id=current_user.id,
        subject_id=obj_in.subject_id,
        subject=obj_in.subject,
        topic=obj_in.topic,
        deck_name=(obj_in.deck_name or "General Deck").strip() or "General Deck",
        document_id=obj_in.document_id,
        document_ids=obj_in.document_ids or ([obj_in.document_id] if obj_in.document_id else []),
        note_id=obj_in.note_id,
        source_excerpt=obj_in.source_excerpt,
        source_type=obj_in.source_type or "manual",
        language=obj_in.language or "English",
        question=obj_in.question.strip(),
        answer=obj_in.answer.strip(),
        difficulty=obj_in.difficulty or "Medium",
        is_bookmarked=bool(obj_in.is_bookmarked),
        next_review_date=datetime.now(timezone.utc),
        mastery_state="new",
    )
    obj = await flashcard_service.create(clean_obj, current_user.id)
    return SuccessResponse(message="Flashcard created successfully", data=_serialize_card(obj))


@router.get("/", response_model=SuccessResponse)
async def get_all_flashcards(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    sort_by: Optional[str] = Query(None, description="Field to sort by (e.g. created_date, last_reviewed)"),
    order: Optional[int] = Query(-1, description="1 for ascending, -1 for descending"),
    due_only: Optional[bool] = Query(None),
    mastery_state: Optional[str] = Query(None),
    deck_name: Optional[str] = Query(None),
    document_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    current_user: UserInDB = Depends(get_current_user),
):
    safe_sort_field = sort_by if sort_by in ALLOWED_SORT_FIELDS else "created_date"
    sort_dir = 1 if order == 1 else -1
    sort = [(safe_sort_field, sort_dir)]

    needs_filter = any([due_only, mastery_state, deck_name, document_id, q])
    fetch_limit = 500 if needs_filter else limit
    fetch_skip = 0 if needs_filter else skip

    objs = await flashcard_service.get_by_user(
        current_user.id,
        skip=fetch_skip,
        limit=fetch_limit,
        filters={},
        sort=sort,
    )
    now_utc = datetime.now(timezone.utc)
    cards = [_serialize_card(obj, now_utc) for obj in objs]

    if deck_name:
        dn_low = deck_name.strip().lower()
        cards = [c for c in cards if (c.get("deck_name") or "General Deck").lower() == dn_low]
    if document_id:
        cards = [
            c
            for c in cards
            if c.get("document_id") == document_id or document_id in (c.get("document_ids") or [])
        ]
    if mastery_state:
        ms_low = mastery_state.strip().lower()
        cards = [c for c in cards if (c.get("mastery_state") or "new").lower() == ms_low]
    if due_only:
        cards = [c for c in cards if c.get("is_due")]
    if q and q.strip():
        kw = q.strip().lower()
        cards = [
            c
            for c in cards
            if kw in (c.get("question") or "").lower()
            or kw in (c.get("answer") or "").lower()
            or kw in (c.get("topic") or "").lower()
            or kw in (c.get("subject") or "").lower()
            or kw in (c.get("deck_name") or "").lower()
        ]

    if needs_filter:
        cards = cards[skip : skip + limit]

    return SuccessResponse(message="Flashcards retrieved successfully", data=cards)


@router.get("/decks", response_model=SuccessResponse)
async def list_flashcard_decks(current_user: UserInDB = Depends(get_current_user)):
    objs = await flashcard_service.get_by_user(
        current_user.id,
        skip=0,
        limit=1000,
        sort=[("created_date", -1)],
    )
    now_utc = datetime.now(timezone.utc)
    decks_map: Dict[str, Dict[str, Any]] = {}
    for obj in objs:
        c = _serialize_card(obj, now_utc)
        d_name = c.get("deck_name") or "General Deck"
        bucket = decks_map.setdefault(
            d_name,
            {
                "deck_name": d_name,
                "total": 0,
                "due": 0,
                "new": 0,
                "learning": 0,
                "difficult": 0,
                "mastered": 0,
                "document_id": c.get("document_id"),
                "subject": c.get("subject"),
                "last_studied": c.get("last_reviewed"),
                "created_date": c.get("created_date"),
            },
        )
        bucket["total"] += 1
        if c.get("is_due"):
            bucket["due"] += 1
        state = c.get("mastery_state") or "new"
        if state in ("new", "learning", "difficult", "mastered"):
            bucket[state] += 1
        if c.get("last_reviewed") and (
            not bucket["last_studied"] or str(c["last_reviewed"]) > str(bucket["last_studied"])
        ):
            bucket["last_studied"] = c["last_reviewed"]

    return SuccessResponse(message="Flashcard decks retrieved", data=list(decks_map.values()))


@router.get("/export")
async def export_flashcards(
    format: str = Query("csv"),
    deck_name: Optional[str] = Query(None),
    current_user: UserInDB = Depends(get_current_user),
):
    objs = await flashcard_service.get_by_user(
        current_user.id,
        skip=0,
        limit=1000,
        sort=[("created_date", -1)],
    )
    cards = [_serialize_card(obj) for obj in objs]
    if deck_name:
        dn_low = deck_name.strip().lower()
        cards = [c for c in cards if (c.get("deck_name") or "General Deck").lower() == dn_low]

    if format.lower() == "json":
        payload = json.dumps(cards, default=str, indent=2)
        return Response(
            content=payload,
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="flashcards.json"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Question", "Answer", "Deck", "Subject", "Topic", "Difficulty", "Mastery"])
    for c in cards:
        writer.writerow(
            [
                _safe_csv_cell(c.get("question")),
                _safe_csv_cell(c.get("answer")),
                _safe_csv_cell(c.get("deck_name")),
                _safe_csv_cell(c.get("subject")),
                _safe_csv_cell(c.get("topic")),
                _safe_csv_cell(c.get("difficulty")),
                _safe_csv_cell(c.get("mastery_state")),
            ]
        )
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="flashcards.csv"'},
    )


@router.patch("/decks/rename", response_model=SuccessResponse)
async def rename_flashcard_deck(
    body: FlashcardDeckRenameRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    old_clean = body.old_name.strip()
    new_clean = body.new_name.strip()
    if not old_clean or not new_clean:
        raise HTTPException(status_code=400, detail="Deck name cannot be blank")

    col = flashcard_service.repo._get_collection()
    res = await col.update_many(
        {"user_id": current_user.id, "deck_name": old_clean},
        {"$set": {"deck_name": new_clean, "updated_at": datetime.now(timezone.utc)}},
    )
    modified = getattr(res, "modified_count", 0)
    if modified == 0:
        raise HTTPException(status_code=404, detail="Deck not found")
    return SuccessResponse(
        message="Deck renamed successfully",
        data={"old_name": old_clean, "new_name": new_clean, "updated_count": modified},
    )


@router.delete("/decks/{deck_name}", response_model=SuccessResponse)
async def delete_flashcard_deck(deck_name: str, current_user: UserInDB = Depends(get_current_user)):
    target = unquote(deck_name).strip()
    col = flashcard_service.repo._get_collection()
    res = await col.delete_many({"user_id": current_user.id, "deck_name": target})
    deleted = getattr(res, "deleted_count", 0)
    if deleted == 0:
        raise HTTPException(status_code=404, detail="Deck not found")
    return SuccessResponse(message="Deck deleted successfully", data={"deleted_count": deleted})


@router.post("/generate", response_model=SuccessResponse)
@limiter.limit("10/minute")
async def generate_flashcards_endpoint(
    request: Request,
    req: FlashcardGenerateRequest,
    idempotency_header: Optional[str] = Header(None, alias="Idempotency-Key"),
    current_user: UserInDB = Depends(get_current_user),
):
    idem_key = (req.idempotency_key or idempotency_header or "").strip() or None
    col = flashcard_service.repo._get_collection()
    if idem_key:
        existing_batch = await col.find(
            {"user_id": current_user.id, "idempotency_key": idem_key}
        ).to_list(length=100)
        if existing_batch:
            return SuccessResponse(
                message="Flashcards retrieved (idempotent)",
                data={"flashcards": [_serialize_card(x) for x in existing_batch], "idempotent": True},
            )

    doc_ids = [d for d in (req.document_ids or []) if d]
    owned_doc_ids: List[str] = []
    doc_names: List[str] = []

    for did in doc_ids:
        doc = await document_repo.get_by_id(did)
        if not doc or doc.user_id != current_user.id:
            raise HTTPException(status_code=404, detail=f"Document not found: {did}")
        if getattr(doc, "processing_status", "") != "Completed":
            raise HTTPException(
                status_code=400,
                detail=f"Document '{doc.original_name or doc.file_name}' is {doc.processing_status}. Wait until processing completes.",
            )
        owned_doc_ids.append(did)
        doc_names.append(doc.original_name or doc.file_name or "Study Material")

    note_doc = None
    if req.note_id:
        db = get_database()
        note_doc = await db["notes"].find_one({"_id": req.note_id, "user_id": current_user.id})
        if not note_doc:
            raise HTTPException(status_code=404, detail="Saved note not found")

    clean_topic = (req.topic or "").strip() or None
    clean_chapter = (req.chapter or "").strip() or None
    clean_subject = (req.subject or "").strip() or (note_doc.get("subject") if note_doc else None)

    if not owned_doc_ids and not note_doc and not clean_topic and not clean_chapter:
        raise HTTPException(
            status_code=400,
            detail="Select at least one completed document, a saved note, or enter a topic/chapter.",
        )

    context_chunks: List[Dict[str, Any]] = []
    source_type = "document"

    if owned_doc_ids:
        q_text = " ".join(x for x in [clean_subject, clean_chapter, clean_topic] if x) or "main concepts, definitions, formulas, and key principles"
        context_chunks.extend(await _gather_context_for_docs(owned_doc_ids, current_user.id, q_text))
        if not context_chunks:
            raise HTTPException(
                status_code=400,
                detail="Selected document(s) contain no extractable text for flashcard generation.",
            )

    if note_doc:
        source_type = "note" if not owned_doc_ids else "document"
        note_text = str(note_doc.get("content") or "").strip()
        if note_text:
            context_chunks.append(
                {
                    "content": note_text[:8000],
                    "metadata": {
                        "document_id": req.note_id,
                        "document_name": note_doc.get("title") or "Saved Note",
                    },
                }
            )

    if not context_chunks and (clean_topic or clean_chapter):
        source_type = "topic"
        label = clean_chapter or clean_topic
        context_chunks = [
            {
                "content": f"Topic focus: {label}. Subject: {clean_subject or 'General'}.",
                "metadata": {"document_id": "topic", "document_name": label},
            }
        ]

    base_name = (
        (req.deck_name or "").strip()
        or (clean_topic or clean_chapter)
        or (note_doc.get("title") if note_doc else None)
        or (re.sub(r"\.[^/.]+$", "", doc_names[0]).replace("-", " ").replace("_", " ") if doc_names else "Study Deck")
    )
    deck_name = base_name[:120]

    # Collect existing questions across same deck / doc so retries don't duplicate
    existing_cards = await flashcard_service.get_by_user(current_user.id, skip=0, limit=500)
    existing_norm_qs = set()
    avoid_list: List[str] = []
    for ec in existing_cards:
        same_scope = (
            (owned_doc_ids and ec.document_id in owned_doc_ids)
            or (ec.deck_name or "General Deck").lower() == deck_name.lower()
        )
        if same_scope and ec.question:
            existing_norm_qs.add(_normalize_question(ec.question))
            avoid_list.append(ec.question)

    prefs = await load_user_ai_preferences(current_user.id)
    eff_lang = req.language or prefs.get("preferred_language") or "English"

    raw_response = await ai_generator.generate_flashcards(
        context_chunks=context_chunks,
        num_flashcards=req.num_flashcards,
        difficulty=req.difficulty or "Medium",
        topic=clean_topic,
        language=eff_lang,
        prefs=prefs,
        subject=clean_subject,
        chapter=clean_chapter,
        avoid_questions=avoid_list,
    )

    cleaned = clean_json_text(raw_response)
    try:
        parsed = json.loads(cleaned)
        flashcards_data = parsed.get("flashcards", parsed) if isinstance(parsed, dict) else parsed
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI returned malformed flashcard JSON: {exc}")

    if not isinstance(flashcards_data, list):
        raise HTTPException(status_code=502, detail="AI response did not contain a valid flashcard array")

    top_excerpt = str((context_chunks[0] or {}).get("content") or "")[:240].strip() if context_chunks else None
    seen_batch: set[str] = set()
    saved_cards: List[Dict[str, Any]] = []
    skipped_duplicates = 0
    now_utc = datetime.now(timezone.utc)

    for item in flashcards_data:
        if not isinstance(item, dict):
            continue
        q_text = str(item.get("question") or item.get("front") or "").strip()
        a_text = str(item.get("answer") or item.get("back") or "").strip()
        if not q_text or not a_text:
            continue
        nq = _normalize_question(q_text)
        if not nq or nq in seen_batch or nq in existing_norm_qs:
            skipped_duplicates += 1
            continue
        seen_batch.add(nq)
        existing_norm_qs.add(nq)

        fc = FlashcardBase(
            user_id=current_user.id,
            subject_id=req.subject_id,
            subject=str(item.get("subject") or clean_subject or deck_name)[:120],
            topic=str(item.get("topic") or clean_topic or clean_chapter or deck_name)[:200],
            deck_name=deck_name,
            document_id=owned_doc_ids[0] if owned_doc_ids else None,
            document_ids=owned_doc_ids,
            note_id=req.note_id,
            source_excerpt=str(item.get("source_excerpt") or top_excerpt or "")[:260] or None,
            source_type=source_type,
            language=eff_lang,
            question=q_text[:2000],
            answer=a_text[:4000],
            difficulty=str(item.get("difficulty") or req.difficulty or "Medium"),
            next_review_date=now_utc,
            mastery_state="new",
            idempotency_key=idem_key,
        )
        created = await flashcard_service.create(fc, current_user.id)
        saved_cards.append(_serialize_card(created, now_utc))

    if not saved_cards and skipped_duplicates == 0:
        raise HTTPException(status_code=502, detail="AI failed to produce any valid flashcard items")

    await record_activity_event(
        current_user.id,
        "flashcard_generated",
        subject=clean_subject or deck_name,
        metadata={"deck_name": deck_name, "count": len(saved_cards)},
        idempotency_key=f"fc_gen_{idem_key}" if idem_key else None,
    )

    return SuccessResponse(
        message="Flashcards generated successfully" if saved_cards else "All generated cards were already in this deck",
        data={
            "flashcards": saved_cards,
            "deck_name": deck_name,
            "skipped_duplicates": skipped_duplicates,
        },
    )


@router.get("/{id}", response_model=SuccessResponse)
async def get_flashcard(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await flashcard_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Flashcard not found")
    return SuccessResponse(message="Flashcard retrieved successfully", data=_serialize_card(obj))


@router.put("/{id}", response_model=SuccessResponse)
async def update_flashcard(
    id: str,
    update_in: FlashcardUpdate,
    current_user: UserInDB = Depends(get_current_user),
):
    update_data = update_in.model_dump(exclude_unset=True)
    updated_obj = await flashcard_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Flashcard not found or update failed")
    return SuccessResponse(message="Flashcard updated successfully", data=_serialize_card(updated_obj))


@router.post("/{id}/review", response_model=SuccessResponse)
@limiter.limit("60/minute")
async def review_flashcard(
    request: Request,
    id: str,
    review_in: Optional[FlashcardReviewRequest] = None,
    current_user: UserInDB = Depends(get_current_user),
):
    card = await flashcard_service.get_by_id(id, current_user.id)
    if not card:
        raise HTTPException(status_code=404, detail="Flashcard not found")

    quality = 4
    if review_in is not None:
        if review_in.quality is not None:
            quality = review_in.quality
        elif review_in.rating is not None:
            key = review_in.rating.strip().lower()
            if key not in _RATING_TO_QUALITY:
                raise HTTPException(status_code=422, detail="Invalid review rating. Use Again, Hard, Good, or Easy.")
            quality = _RATING_TO_QUALITY[key]

    now_utc = datetime.now(timezone.utc)
    sm2_fields = _compute_sm2(card, quality, now_utc)
    updated = await flashcard_service.update(id, current_user.id, sm2_fields)

    await record_activity_event(
        current_user.id,
        "flashcard_reviewed",
        resource_id=id,
        subject=getattr(card, "subject", None),
        metadata={"quality": quality, "mastery_state": sm2_fields["mastery_state"]},
    )

    return SuccessResponse(message="Flashcard review recorded", data=_serialize_card(updated, now_utc))


@router.post("/{id}/regenerate", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def regenerate_single_flashcard(
    request: Request,
    id: str,
    current_user: UserInDB = Depends(get_current_user),
):
    card = await flashcard_service.get_by_id(id, current_user.id)
    if not card:
        raise HTTPException(status_code=404, detail="Flashcard not found")

    doc_ids = list(getattr(card, "document_ids", None) or ([card.document_id] if card.document_id else []))
    context_chunks: List[Dict[str, Any]] = []
    if doc_ids:
        owned = []
        for did in doc_ids:
            doc = await document_repo.get_by_id(did)
            if doc and doc.user_id == current_user.id and getattr(doc, "processing_status", "") == "Completed":
                owned.append(did)
        if owned:
            context_chunks = await _gather_context_for_docs(owned, current_user.id, card.topic or card.question, top_k=8)

    if not context_chunks:
        context_chunks = [
            {
                "content": f"Topic: {card.topic or card.deck_name or 'Study Concept'}. Subject: {card.subject or 'General'}.",
                "metadata": {"document_id": card.document_id or "topic"},
            }
        ]

    prefs = await load_user_ai_preferences(current_user.id)
    raw = await ai_generator.generate_flashcards(
        context_chunks=context_chunks,
        num_flashcards=1,
        difficulty=card.difficulty or "Medium",
        topic=card.topic,
        language=card.language or "English",
        prefs=prefs,
        subject=card.subject,
        avoid_questions=[card.question],
    )
    try:
        parsed = json.loads(clean_json_text(raw))
        items = parsed.get("flashcards", parsed) if isinstance(parsed, dict) else parsed
        first = next((x for x in (items or []) if isinstance(x, dict) and (x.get("question") or x.get("front"))), None)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI returned malformed flashcard JSON: {exc}")

    if not first:
        raise HTTPException(status_code=502, detail="AI did not return a replacement flashcard")

    new_q = str(first.get("question") or first.get("front")).strip()[:2000]
    new_a = str(first.get("answer") or first.get("back") or card.answer).strip()[:4000]
    updated = await flashcard_service.update(
        id,
        current_user.id,
        {
            "question": new_q,
            "answer": new_a,
            "source_excerpt": str(first.get("source_excerpt") or card.source_excerpt or "")[:260] or None,
        },
    )
    return SuccessResponse(message="Flashcard regenerated", data=_serialize_card(updated))


@router.delete("/{id}", response_model=SuccessResponse)
async def delete_flashcard(id: str, current_user: UserInDB = Depends(get_current_user)):
    success = await flashcard_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Flashcard not found or delete failed")
    return SuccessResponse(message="Flashcard deleted successfully")
