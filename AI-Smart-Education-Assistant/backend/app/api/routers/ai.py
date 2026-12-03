import json
import logging
import os
import re
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request
from pydantic import BaseModel, Field, field_validator

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.limiter import limiter
from app.core.llm_safety import load_user_ai_preferences, strip_dangerous_html
from app.models.mindmap import MindMapBase
from app.models.note import NoteBase
from app.models.user import UserInDB
from app.repositories.document import document_repo
from app.repositories.mindmap import mindmap_repo
from app.repositories.note import note_repo
from app.schemas.response import SuccessResponse
from app.services.activity_service import record_activity_event
from app.services.ai.document_processor import document_processor
from app.services.ai.chunking import chunker
from app.services.ai.rag_service import rag_service
from app.services.ai.generator import ai_generator
from app.services.ai.agent_parser import agent_parser

router = APIRouter()
logger = logging.getLogger(__name__)

class ProcessDocumentRequest(BaseModel):
    document_id: str
    file_path: str
    file_type: str
    subject_id: Optional[str] = None

class ChatMessage(BaseModel):
    role: str
    content: str

class ChatQueryRequest(BaseModel):
    query: str
    chat_history: Optional[List[ChatMessage]] = None

class GenerateNotesRequest(BaseModel):
    document_id: Optional[str] = None
    note_id: Optional[str] = None
    topic: Optional[str] = Field(default=None, max_length=300)
    note_type: str = Field(default="Summary Notes", max_length=60)
    subject: Optional[str] = Field(default="General", max_length=120)
    chapter: Optional[str] = Field(default=None, max_length=120)
    academic_level: Optional[str] = Field(default="College", max_length=60)
    language: Optional[str] = Field(default=None, max_length=40)
    title: Optional[str] = Field(default=None, max_length=200)
    save: bool = True
    idempotency_key: Optional[str] = Field(default=None, max_length=128)

    @field_validator("topic")
    @classmethod
    def validate_topic(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = strip_dangerous_html(v).strip()
        if len(cleaned) < 2:
            raise ValueError("Topic must be at least 2 non-whitespace characters")
        if len(cleaned) > 300:
            raise ValueError("Topic cannot exceed 300 characters")
        return cleaned

class TeacherChatRequest(BaseModel):
    query: str
    mode: str = "Beginner"
    language: str = "English"
    note_id: Optional[str] = None
    chat_history: Optional[List[ChatMessage]] = None

class GenerateQuizRequest(BaseModel):
    topic_query: str
    difficulty: str = "Medium"
    num_questions: int = Field(5, ge=1, le=50)

class GenerateFlashcardsRequest(BaseModel):
    topic_query: str = "main concepts"
    document_id: Optional[str] = None
    note_id: Optional[str] = None
    num_flashcards: int = Field(5, ge=1, le=50)

class GenerateStudyPlanRequest(BaseModel):
    topics: str
    days: int = Field(..., ge=1, le=365)
    hours_per_day: int = Field(..., ge=1, le=24)

class AgentIntentRequest(BaseModel):
    transcript: str
    current_page: str

async def background_process_document(file_path: str, file_type: str, metadata: dict):
    doc_id = metadata.get("document_id")
    user_id = metadata.get("user_id")
    try:
        text = await document_processor.extract_text_async(file_path, file_type)
        chunks = chunker.create_chunks(text, metadata)
        await rag_service.store_documents_async(chunks)

        if doc_id and user_id:
            await document_repo.update(
                doc_id,
                user_id,
                {
                    "processing_status": "Completed",
                    "ocr_status": "Completed" if file_type.lower() in {"png", "jpg", "jpeg", "gif", "webp"} else "Not Needed",
                    "embedding_status": "Completed" if chunks else "Empty",
                },
            )
        logger.info(f"Successfully processed document {doc_id}")
    except Exception as e:
        logger.error(f"Error in background_process_document: {str(e)}", exc_info=True)
        if doc_id and user_id:
            try:
                await document_repo.update(
                    doc_id,
                    user_id,
                    {"processing_status": "Failed", "embedding_status": "Failed"},
                )
            except Exception:
                pass

async def _get_owned_doc(document_id: str, user_id: str):
    doc = await document_repo.get_by_id(document_id)
    if not doc or doc.user_id != user_id:
        return None
    return doc

@router.post("/process-document", response_model=SuccessResponse)
async def process_document(
    request: ProcessDocumentRequest,
    background_tasks: BackgroundTasks,
    current_user: UserInDB = Depends(get_current_user)
):
    doc = await _get_owned_doc(request.document_id, current_user.id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    upload_root = os.path.abspath(settings.UPLOAD_DIRECTORY)
    target_path = os.path.abspath(request.file_path)
    if not target_path.startswith(upload_root + os.sep) or target_path != os.path.abspath(doc.storage_path):
        raise HTTPException(status_code=400, detail="Invalid file path for document")

    metadata = {
        "document_id": request.document_id,
        "user_id": current_user.id,
        "subject_id": request.subject_id or ""
    }
    
    background_tasks.add_task(
        background_process_document,
        target_path,
        request.file_type,
        metadata
    )
    
    return SuccessResponse(message="Document processing started in the background")

@router.post("/chat", response_model=SuccessResponse)
async def chat(
    request: ChatQueryRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    context_chunks = await rag_service.similarity_search_async(request.query, current_user.id, top_k=5)
    history_dicts = [msg.model_dump() for msg in request.chat_history] if request.chat_history else None
    response_text = await ai_generator.generate_chat_response(request.query, context_chunks, history_dicts)
    return SuccessResponse(message="Chat response generated", data={"response": response_text, "context_used": len(context_chunks)})

@router.post("/generate/quiz", response_model=SuccessResponse)
async def generate_quiz(
    request: GenerateQuizRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    context_chunks = await rag_service.similarity_search_async(request.topic_query, current_user.id, top_k=10)
    if not context_chunks:
        raise HTTPException(status_code=400, detail="No relevant study material found for this topic.")
    quiz_json_str = await ai_generator.generate_quiz(context_chunks, request.difficulty, request.num_questions)
    try:
        quiz_data = json.loads(quiz_json_str)
    except Exception:
        quiz_data = quiz_json_str
    return SuccessResponse(message="Quiz generated successfully", data={"quiz": quiz_data})

@router.post("/generate/flashcards", response_model=SuccessResponse)
async def generate_flashcards(
    request: GenerateFlashcardsRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    query = request.topic_query or "main concepts and definitions"
    doc_ids = None
    context_chunks = []
    if request.note_id:
        note = await note_repo.get_by_id(request.note_id, user_id=current_user.id)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        context_chunks = [{"content": note.content[:8000], "metadata": {"document_name": note.title, "note_id": note.id}}]
    elif request.document_id:
        doc = await _get_owned_doc(request.document_id, current_user.id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        doc_ids = [request.document_id]

    if not context_chunks:
        context_chunks = await rag_service.similarity_search_async(
            query, current_user.id, top_k=15, document_ids=doc_ids
        )
    if not context_chunks:
        raise HTTPException(status_code=400, detail="No relevant study material found to generate flashcards.")
    flashcards_json_str = await ai_generator.generate_flashcards(context_chunks, request.num_flashcards)
    try:
        data = json.loads(flashcards_json_str)
        flashcards_data = data.get("flashcards", data) if isinstance(data, dict) else data
    except Exception:
        flashcards_data = flashcards_json_str
    return SuccessResponse(message="Flashcards generated successfully", data={"flashcards": flashcards_data})

@router.post("/generate/study-plan", response_model=SuccessResponse)
async def generate_study_plan(
    request: GenerateStudyPlanRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    plan_text = await ai_generator.generate_study_plan(request.topics, request.days, request.hours_per_day)
    return SuccessResponse(message="Study plan generated successfully", data={"study_plan": plan_text})


async def _run_generate_notes(payload: GenerateNotesRequest, current_user: UserInDB):
    if payload.idempotency_key:
        coll = note_repo._get_collection()
        existing = await coll.find_one({"user_id": current_user.id, "idempotency_key": payload.idempotency_key})
        if existing:
            from app.models.note import NoteInDB
            existing_obj = NoteInDB(**existing)
            return SuccessResponse(
                message="Notes retrieved successfully",
                data={"notes": existing_obj.content, "note": existing_obj.model_dump(), "deduplicated": True},
            )

    prefs = await load_user_ai_preferences(current_user.id)
    eff_language = payload.language or prefs.get("preferred_language") or "English"
    note_title = payload.title

    if payload.topic and not payload.document_id:
        notes_text = await ai_generator.generate_notes_for_topic(
            payload.topic,
            payload.note_type,
            subject=payload.subject,
            academic_level=payload.academic_level,
            language=eff_language,
            prefs=prefs,
        )
        note_title = note_title or f"{payload.topic[:80]} ({payload.note_type})"
    else:
        if not payload.document_id:
            raise HTTPException(status_code=400, detail="Either a document_id or a topic must be provided.")
        doc = await _get_owned_doc(payload.document_id, current_user.id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        proc_status = str(getattr(doc, "processing_status", "") or "").lower()
        if proc_status in {"pending", "processing", "failed"}:
            raise HTTPException(
                status_code=400,
                detail=f"Document is not ready (status: {doc.processing_status}). Wait until processing completes.",
            )

        context_chunks = await rag_service.similarity_search_async(
            payload.chapter or "main concepts and topics",
            current_user.id,
            top_k=15,
            document_ids=[payload.document_id],
        )
        if not context_chunks and doc.storage_path and os.path.exists(doc.storage_path):
            try:
                extracted_text = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
                if extracted_text and extracted_text.strip():
                    context_chunks = [{
                        "content": extracted_text[:12000],
                        "metadata": {"document_id": payload.document_id, "document_name": doc.original_name},
                    }]
            except Exception as e:
                logger.warning(f"Failed disk extraction for doc {payload.document_id}: {e}")

        if not context_chunks:
            raise HTTPException(
                status_code=400,
                detail="No extractable text or indexed study chunks found for this document.",
            )

        notes_text = await ai_generator.generate_notes(
            context_chunks,
            payload.note_type,
            subject=payload.subject or getattr(doc, "subject_id", None),
            academic_level=payload.academic_level,
            language=eff_language,
            prefs=prefs,
        )
        raw_name = doc.original_name or doc.file_name or "Document Notes"
        note_title = note_title or f"{re.sub(r'[.][^.]+$', '', raw_name)[:80]} — {payload.note_type}"

    saved_note_dict = None
    if payload.save and notes_text and notes_text.strip():
        created = await note_repo.create(
            NoteBase(
                user_id=current_user.id,
                title=strip_dangerous_html(note_title or "Study Notes").strip()[:200],
                content=strip_dangerous_html(notes_text).strip(),
                document_id=payload.document_id,
                topic=payload.topic,
                subject=(payload.subject or "General").strip()[:120],
                chapter=payload.chapter.strip()[:120] if payload.chapter else None,
                academic_level=(payload.academic_level or "College").strip()[:60],
                language=eff_language,
                note_type=payload.note_type,
                idempotency_key=payload.idempotency_key,
            ),
            user_id=current_user.id,
        )
        saved_note_dict = created.model_dump()
        try:
            await record_activity_event(
                current_user.id,
                "note_generated",
                resource_id=created.id,
                subject=created.subject,
                metadata={"document_id": payload.document_id, "title": created.title},
            )
        except Exception:
            pass

    return SuccessResponse(
        message="Notes generated successfully",
        data={"notes": notes_text, "note": saved_note_dict},
    )


@router.post("/generate/notes", response_model=SuccessResponse)
@limiter.limit("15/minute")
async def generate_notes(
    request: Request,
    payload: GenerateNotesRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    return await _run_generate_notes(payload, current_user)


@router.post("/generate/notes/topic", response_model=SuccessResponse)
@limiter.limit("15/minute")
async def generate_notes_from_topic(
    request: Request,
    payload: GenerateNotesRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    if not payload.topic:
        raise HTTPException(status_code=422, detail="Topic is required for topic note generation")
    payload.document_id = None
    return await _run_generate_notes(payload, current_user)


@router.post("/generate/notes/document", response_model=SuccessResponse)
@limiter.limit("15/minute")
async def generate_notes_from_document(
    request: Request,
    payload: GenerateNotesRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    if not payload.document_id:
        raise HTTPException(status_code=422, detail="document_id is required for document note generation")
    return await _run_generate_notes(payload, current_user)

class GenerateMindMapRequest(BaseModel):
    document_id: Optional[str] = None
    note_id: Optional[str] = None
    title: Optional[str] = Field(default=None, max_length=200)
    save: bool = True
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


def _normalize_and_layout_mindmap(raw_data: dict, fallback_root: str) -> dict:
    """Deduplicate nodes, enforce edge integrity, repair orphans, and lay out a collision-free hierarchy."""
    raw_nodes = raw_data.get("nodes") if isinstance(raw_data, dict) else []
    raw_edges = raw_data.get("edges") if isinstance(raw_data, dict) else []
    if not isinstance(raw_nodes, list):
        raw_nodes = []
    if not isinstance(raw_edges, list):
        raw_edges = []

    seen_labels: dict[str, str] = {}
    id_remap: dict[str, str] = {}
    nodes_by_id: dict[str, dict] = {}

    for idx, node in enumerate(raw_nodes):
        if not isinstance(node, dict):
            continue
        raw_id = str(node.get("id") or f"n-{idx + 1}")
        label = strip_dangerous_html(str((node.get("data") or {}).get("label") or node.get("label") or raw_id)).strip()[:100]
        if not label:
            continue
        norm_label = re.sub(r"\s+", " ", label.lower())
        if norm_label in seen_labels:
            id_remap[raw_id] = seen_labels[norm_label]
            # Merge richer description if present
            canon = nodes_by_id[seen_labels[norm_label]]
            desc_new = str((node.get("data") or {}).get("description") or node.get("description") or "").strip()
            if desc_new and not canon["data"].get("description"):
                canon["data"]["description"] = strip_dangerous_html(desc_new)[:400]
            continue

        seen_labels[norm_label] = raw_id
        id_remap[raw_id] = raw_id
        desc = strip_dangerous_html(str((node.get("data") or {}).get("description") or node.get("description") or "")).strip()[:400]
        nodes_by_id[raw_id] = {
            "id": raw_id,
            "data": {"label": label, "description": desc},
            "position": {"x": 0, "y": 0},
            "style": node.get("style") or {
                "background": "#ffffff",
                "border": "2px solid #3b82f6",
                "borderRadius": "10px",
                "padding": "10px 14px",
                "fontSize": "12px",
                "fontWeight": "600",
            },
        }

    if not nodes_by_id:
        root_id = "1"
        nodes_by_id[root_id] = {
            "id": root_id,
            "data": {"label": strip_dangerous_html(fallback_root or "Study Concepts")[:80], "description": "Central topic"},
            "position": {"x": 0, "y": 0},
        }

    root_id = next(iter(nodes_by_id.keys()))
    clean_edges: list[dict] = []
    seen_edges: set[tuple[str, str]] = set()
    children_map: dict[str, list[str]] = {nid: [] for nid in nodes_by_id}
    has_parent: set[str] = {root_id}

    for edge in raw_edges:
        if not isinstance(edge, dict):
            continue
        src = id_remap.get(str(edge.get("source") or ""))
        tgt = id_remap.get(str(edge.get("target") or ""))
        if not src or not tgt or src == tgt:
            continue
        if (src, tgt) in seen_edges:
            continue
        seen_edges.add((src, tgt))
        clean_edges.append({
            "id": str(edge.get("id") or f"e-{src}-{tgt}"),
            "source": src,
            "target": tgt,
            "label": strip_dangerous_html(str(edge.get("label") or "")).strip()[:60] or None,
            "animated": bool(edge.get("animated", False)),
        })
        children_map[src].append(tgt)
        has_parent.add(tgt)

    # Connect any disconnected orphan nodes to root
    for nid in list(nodes_by_id.keys()):
        if nid not in has_parent:
            clean_edges.append({"id": f"e-{root_id}-{nid}", "source": root_id, "target": nid})
            children_map[root_id].append(nid)
            has_parent.add(nid)

    # Non-overlapping BFS hierarchical layout
    depth_map: dict[str, int] = {root_id: 0}
    bfs = [root_id]
    visited = {root_id}
    while bfs:
        curr = bfs.pop(0)
        for ch in children_map.get(curr, []):
            if ch not in visited:
                visited.add(ch)
                depth_map[ch] = depth_map[curr] + 1
                bfs.append(ch)
    for nid in nodes_by_id:
        depth_map.setdefault(nid, 1)

    rows: dict[int, list[str]] = {}
    for nid, d in depth_map.items():
        rows.setdefault(d, []).append(nid)

    x_gap = 240
    y_gap = 150
    for d, row_ids in rows.items():
        total_w = (len(row_ids) - 1) * x_gap
        start_x = -total_w / 2.0
        for idx, nid in enumerate(row_ids):
            nodes_by_id[nid]["position"] = {
                "x": round(start_x + idx * x_gap, 1),
                "y": round(d * y_gap, 1),
            }

    nodes_by_id[root_id]["style"] = {
        "background": "#2563eb",
        "color": "#ffffff",
        "border": "2px solid #1d4ed8",
        "borderRadius": "12px",
        "padding": "12px 18px",
        "fontWeight": "700",
    }

    return {"nodes": list(nodes_by_id.values()), "edges": clean_edges}


@router.post("/generate/mindmap", response_model=SuccessResponse)
@limiter.limit("15/minute")
async def generate_mindmap(
    request: Request,
    payload: GenerateMindMapRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    if payload.idempotency_key:
        coll = mindmap_repo._get_collection()
        existing = await coll.find_one({"user_id": current_user.id, "idempotency_key": payload.idempotency_key})
        if existing:
            from app.models.mindmap import MindMapInDB
            obj = MindMapInDB(**existing)
            return SuccessResponse(
                message="Mind Map retrieved successfully",
                data={"mindmap": {"nodes": obj.nodes, "edges": obj.edges}, "saved_mindmap": obj.model_dump(), "deduplicated": True},
            )

    context_chunks = []
    doc_title = payload.title or "Study Material"
    doc_id = payload.document_id
    note_id = payload.note_id

    if note_id:
        note = await note_repo.get_by_id(note_id, user_id=current_user.id)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        doc_title = payload.title or note.title
        doc_id = note.document_id
        context_chunks = [{"content": note.content[:10000], "metadata": {"note_id": note.id, "document_name": note.title}}]
    else:
        if not doc_id:
            raise HTTPException(status_code=422, detail="Either document_id or note_id is required")
        doc = await _get_owned_doc(doc_id, current_user.id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        proc_status = str(getattr(doc, "processing_status", "") or "").lower()
        if proc_status in {"pending", "processing", "failed"}:
            raise HTTPException(
                status_code=400,
                detail=f"Document is not ready (status: {doc.processing_status}). Wait until processing completes.",
            )
        doc_title = payload.title or doc.original_name or doc.file_name or "Study Material"
        context_chunks = await rag_service.similarity_search_async(
            "main concepts and topics",
            current_user.id,
            top_k=15,
            document_ids=[doc_id],
        )
        if not context_chunks and doc.storage_path and os.path.exists(doc.storage_path):
            try:
                extracted_text = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
                if extracted_text and extracted_text.strip():
                    context_chunks = [{"content": extracted_text[:10000], "metadata": {"document_id": doc_id, "document_name": doc_title}}]
            except Exception as e:
                logger.warning(f"Failed disk extraction for mindmap {doc_id}: {e}")
        if not context_chunks:
            raise HTTPException(status_code=400, detail="Document has no extractable text or indexed chunks yet.")

    prefs = await load_user_ai_preferences(current_user.id)
    mindmap_json_str = await ai_generator.generate_mindmap(context_chunks, topic_name=doc_title, prefs=prefs)

    try:
        clean_json = re.sub(r"```json\s*|```", "", mindmap_json_str, flags=re.IGNORECASE).strip()
        raw_parsed = json.loads(clean_json) if isinstance(clean_json, str) else mindmap_json_str
    except Exception as e:
        logger.warning(f"Failed to parse mindmap JSON: {e}")
        raise HTTPException(status_code=502, detail="AI returned malformed mind map data. Please retry.")

    clean_title = re.sub(r"[.][^.]+$", "", doc_title)
    normalized = _normalize_and_layout_mindmap(raw_parsed, clean_title)

    saved_mm = None
    if payload.save and normalized["nodes"]:
        created = await mindmap_repo.create(
            MindMapBase(
                user_id=current_user.id,
                title=strip_dangerous_html(clean_title or "Mind Map").strip()[:200],
                document_id=doc_id,
                note_id=note_id,
                nodes=normalized["nodes"],
                edges=normalized["edges"],
                idempotency_key=payload.idempotency_key,
            ),
            user_id=current_user.id,
        )
        saved_mm = created.model_dump()
        try:
            await record_activity_event(
                current_user.id,
                "mindmap_generated",
                resource_id=created.id,
                metadata={"document_id": doc_id, "note_id": note_id},
            )
        except Exception:
            pass

    return SuccessResponse(
        message="Mind Map generated successfully",
        data={"mindmap": normalized, "saved_mindmap": saved_mm},
    )

@router.post("/chat/teacher", response_model=SuccessResponse)
async def chat_teacher(
    request: TeacherChatRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    context_chunks = []
    if request.note_id:
        note = await note_repo.get_by_id(request.note_id, user_id=current_user.id)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        context_chunks = [{"content": note.content[:8000], "metadata": {"note_id": note.id, "document_name": note.title}}]
    else:
        context_chunks = await rag_service.similarity_search_async(request.query, current_user.id, top_k=5)
    prefs = await load_user_ai_preferences(current_user.id)
    history_dicts = [msg.model_dump() for msg in request.chat_history] if request.chat_history else None
    response_text = await ai_generator.generate_teacher_response(request.query, context_chunks, request.mode, history_dicts, request.language, prefs=prefs)
    return SuccessResponse(message="Teacher response generated successfully", data={"response": response_text})

class MockTestRequest(BaseModel):
    document_id: Optional[str] = None
    note_id: Optional[str] = None
    language: str = "English"
    difficulty: str = "Medium"
    chat_history: Optional[List[ChatMessage]] = None

class MockTestEvaluateRequest(BaseModel):
    document_id: Optional[str] = None
    note_id: Optional[str] = None
    language: str = "English"
    user_answer: str = Field(..., min_length=1, max_length=4000)
    chat_history: Optional[List[ChatMessage]] = None

    @field_validator("user_answer")
    @classmethod
    def non_blank_answer(cls, v: str) -> str:
        cleaned = strip_dangerous_html(v).strip()
        if not cleaned:
            raise ValueError("Answer cannot be empty or whitespace only")
        return cleaned


async def _strict_mock_context(user_id: str, document_id: Optional[str], note_id: Optional[str], query: str) -> List[dict]:
    if note_id:
        note = await note_repo.get_by_id(note_id, user_id=user_id)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        return [{"content": note.content[:10000], "metadata": {"note_id": note.id, "document_name": note.title}}]
    if document_id:
        doc = await _get_owned_doc(document_id, user_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        proc_status = str(getattr(doc, "processing_status", "") or "").lower()
        if proc_status in {"pending", "processing", "failed"}:
            raise HTTPException(status_code=400, detail=f"Document is not ready (status: {doc.processing_status})")
        chunks = await rag_service.similarity_search_async(query, user_id, top_k=12, document_ids=[document_id])
        if not chunks and doc.storage_path and os.path.exists(doc.storage_path):
            try:
                extracted = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
                if extracted and extracted.strip():
                    chunks = [{"content": extracted[:10000], "metadata": {"document_id": document_id, "document_name": doc.original_name}}]
            except Exception as e:
                logger.warning(f"Failed disk extraction for mock test doc {document_id}: {e}")
        if not chunks:
            raise HTTPException(status_code=400, detail="Document has no indexed study content yet.")
        return chunks
    raise HTTPException(status_code=422, detail="Either document_id or note_id is required")


@router.post("/mock-test/question", response_model=SuccessResponse)
async def generate_mock_test_question(
    request: MockTestRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    context_chunks = await _strict_mock_context(current_user.id, request.document_id, request.note_id, "main concepts and topics")
    history_dicts = [msg.model_dump() for msg in request.chat_history] if request.chat_history else None
    asked = [m["content"] for m in (history_dicts or []) if m.get("role") == "assistant"]
    prefs = await load_user_ai_preferences(current_user.id)
    question = await ai_generator.generate_mock_test_question(
        context_chunks,
        request.language,
        history_dicts,
        difficulty=request.difficulty,
        asked_questions=asked,
        prefs=prefs,
    )
    return SuccessResponse(message="Question generated successfully", data={"response": question})

@router.post("/mock-test/evaluate", response_model=SuccessResponse)
async def evaluate_mock_test_answer(
    request: MockTestEvaluateRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    context_chunks = await _strict_mock_context(current_user.id, request.document_id, request.note_id, request.user_answer)
    history_dicts = [msg.model_dump() for msg in request.chat_history] if request.chat_history else None
    question_text = next((m["content"] for m in reversed(history_dicts or []) if m.get("role") == "assistant"), "Oral Question")
    prefs = await load_user_ai_preferences(current_user.id)
    structured = await ai_generator.evaluate_mock_test_structured(
        question=question_text,
        user_answer=request.user_answer,
        context_chunks=context_chunks,
        language=request.language,
        prefs=prefs,
    )
    formatted = (
        f"**Score:** {structured['score']} / {structured['max_score']} ({structured['verdict']})\n\n"
        f"{structured['rubric_notes']}\n\n"
        + (f"**Improvement Tip:** {structured['improvement_tip']}" if structured.get("improvement_tip") else "")
    )
    return SuccessResponse(
        message="Answer evaluated successfully",
        data={"response": formatted, "evaluation": structured},
    )

@router.post("/agent/intent", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def get_agent_intent(
    request: Request,
    body: AgentIntentRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    intent_data = await agent_parser.parse_intent(body.transcript, body.current_page)
    return SuccessResponse(message="Intent parsed successfully", data=intent_data)
