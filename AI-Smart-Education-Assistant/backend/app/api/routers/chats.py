import asyncio
from datetime import datetime, timezone
import logging
import secrets
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.core.llm_safety import load_user_ai_preferences, strip_dangerous_html
from app.models.chat import ChatBase, ChatMessageBase
from app.models.user import UserInDB
from app.repositories.chat import chat_message_repo, chat_repo
from app.repositories.document import document_repo
from app.schemas.response import SuccessResponse
from app.services.ai.generator import ai_generator
from app.services.ai.rag_service import rag_service
from app.services.chat import chat_service

logger = logging.getLogger(__name__)
router = APIRouter()

# Per-session lock prevents interleaved concurrent sends corrupting conversation turn order
_session_locks: Dict[str, asyncio.Lock] = {}


def _get_session_lock(chat_id: str) -> asyncio.Lock:
    lock = _session_locks.get(chat_id)
    if lock is None:
        lock = asyncio.Lock()
        _session_locks[chat_id] = lock
    return lock


class ChatCreateRequest(BaseModel):
    title: Optional[str] = Field(default="New Chat", max_length=200)
    documentIds: Optional[List[str]] = []
    chat_type: Optional[str] = "General"
    language: Optional[str] = "English"


class ChatUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    messages: Optional[List[dict]] = None
    document_ids: Optional[List[str]] = None
    chat_type: Optional[str] = None
    language: Optional[str] = None
    is_pinned: Optional[bool] = None
    total_questions: Optional[int] = None
    total_tokens: Optional[int] = None

    @model_validator(mode="before")
    @classmethod
    def check_aliases(cls, values: Any) -> Any:
        if isinstance(values, dict):
            if "documentIds" in values and "document_ids" not in values:
                values["document_ids"] = values["documentIds"]
            if "pinned" in values and "is_pinned" not in values:
                values["is_pinned"] = values["pinned"]
        return values


class MessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    language: Optional[str] = None
    images: Optional[List[str]] = None
    document_ids: Optional[List[str]] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=128)

    @field_validator("message")
    @classmethod
    def validate_message_non_empty(cls, v: str) -> str:
        cleaned = strip_dangerous_html(v).strip()
        if not cleaned:
            raise ValueError("Message cannot be empty or whitespace only")
        if len(cleaned) > 4000:
            raise ValueError("Message cannot exceed 4000 characters")
        return cleaned


class RegenerateRequest(BaseModel):
    language: Optional[str] = None
    document_ids: Optional[List[str]] = None


async def _filter_owned_doc_ids(
    doc_ids: Optional[List[str]],
    user_id: str,
) -> tuple[List[str], List[str], Dict[str, str]]:
    owned_ids: List[str] = []
    doc_names: List[str] = []
    doc_name_map: Dict[str, str] = {}
    if not doc_ids:
        return owned_ids, doc_names, doc_name_map
    for did in doc_ids:
        if not did:
            continue
        d = await document_repo.get_by_id(did)
        if d and d.user_id == user_id:
            owned_ids.append(did)
            name = getattr(d, "original_name", None) or getattr(d, "file_name", None) or "Document"
            doc_names.append(name)
            doc_name_map[str(did)] = name
    return owned_ids, doc_names, doc_name_map


def _build_citations(context_chunks: List[Dict[str, Any]], doc_name_map: Dict[str, str]) -> List[Dict[str, Any]]:
    citations: List[Dict[str, Any]] = []
    seen = set()
    for chunk in context_chunks or []:
        text = (chunk.get("content") or "").strip()
        if not text:
            continue
        meta = chunk.get("metadata") or {}
        doc_id = str(meta.get("document_id") or "")
        doc_name = str(meta.get("document_name") or doc_name_map.get(doc_id) or "Uploaded Document")
        page = meta.get("page") or meta.get("chunk_number")
        key = (doc_id, page, text[:80])
        if key in seen:
            continue
        seen.add(key)

        raw_score = chunk.get("score")
        if isinstance(raw_score, (int, float)):
            # Chroma distance (0 = identical) -> confidence [0.10..0.99]
            confidence = round(max(0.10, min(0.99, 1.0 - float(raw_score) * 0.5)), 2)
        else:
            confidence = 0.78

        citations.append(
            {
                "document_id": doc_id,
                "documentName": doc_name,
                "page": int(page) + 1 if isinstance(page, int) and meta.get("page") is None else page,
                "confidence": confidence,
                "text": text[:650],
            }
        )
    return citations[:8]


async def _retrieve_context(query: str, user_id: str, doc_ids: List[str]) -> List[Dict[str, Any]]:
    if not doc_ids:
        return []
    try:
        return await rag_service.similarity_search_async(
            query,
            user_id,
            top_k=5,
            document_ids=doc_ids,
        )
    except Exception as exc:
        logger.warning(f"RAG retrieval skipped due to error: {exc}")
        return []


def _find_idempotent_turn(messages: List[Dict[str, Any]], idempotency_key: Optional[str]) -> Optional[Dict[str, Any]]:
    if not idempotency_key:
        return None
    for idx, m in enumerate(messages or []):
        if m.get("role") == "user" and m.get("idempotency_key") == idempotency_key:
            # Find paired assistant turn right after
            if idx + 1 < len(messages) and messages[idx + 1].get("role") == "assistant":
                return messages[idx + 1]
    return None


async def _persist_chat_turn(
    chat_id: str,
    user_id: str,
    new_messages: List[Dict[str, Any]],
    user_msg: Dict[str, Any],
    assistant_msg: Dict[str, Any],
    topics: List[str],
    citations: List[Dict[str, Any]],
    grounded: bool,
    language: str,
    save_individual_docs: bool = True,
) -> None:
    total_q = len([m for m in new_messages if m.get("role") == "user"])
    total_tok = sum(max(1, len(str(m.get("content") or "")) // 4) for m in new_messages)
    patch = {
        "messages": new_messages,
        "total_questions": total_q,
        "total_tokens": total_tok,
        "topics": topics,
        "citations": citations,
        "grounded": grounded,
        "language": language,
    }
    last_exc = None
    for attempt in range(2):
        try:
            updated = await chat_service.update(chat_id, user_id, patch)
            if not updated:
                raise RuntimeError("Failed to update chat document")
            if save_individual_docs:
                for msg in (user_msg, assistant_msg):
                    try:
                        await chat_message_repo.create(
                            ChatMessageBase(
                                chat_id=chat_id,
                                user_id=user_id,
                                role=msg["role"],
                                content=msg["content"],
                                citations=msg.get("citations") or [],
                                topics=msg.get("topics") or [],
                                grounded=bool(msg.get("grounded", False)),
                                idempotency_key=msg.get("idempotency_key"),
                            ),
                            user_id=user_id,
                        )
                    except Exception as exc_msg:
                        logger.warning(f"chat_messages insert warning: {exc_msg}")
            return
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                await asyncio.sleep(0.15)
    raise HTTPException(status_code=500, detail=f"Failed to persist conversation turn: {last_exc}")


@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_chat(
    obj_in: ChatCreateRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    owned_ids, _, _ = await _filter_owned_doc_ids(obj_in.documentIds, current_user.id)
    title = strip_dangerous_html(obj_in.title or "New Chat").strip() or "New Chat"
    chat_base = ChatBase(
        user_id=current_user.id,
        title=title[:200],
        document_ids=owned_ids,
        chat_type=obj_in.chat_type or "General",
        language=obj_in.language or "English",
    )
    obj = await chat_service.create(chat_base, current_user.id)
    return SuccessResponse(message="Chat created successfully", data=obj.model_dump())


@router.get("/", response_model=SuccessResponse)
async def get_all_chats(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    q: Optional[str] = Query(None, description="Search keyword across title and message content"),
    sort_by: Optional[str] = Query(None, description="Field to sort by (e.g. created_at)"),
    order: Optional[int] = Query(-1, description="1 for ascending, -1 for descending"),
    current_user: UserInDB = Depends(get_current_user),
):
    sort = [(sort_by, order)] if sort_by else [("updated_at", -1)]
    if q and q.strip():
        kw = q.strip().lower()
        all_objs = await chat_service.get_by_user(current_user.id, skip=0, limit=500, filters={}, sort=sort)
        matched = [
            c
            for c in all_objs
            if kw in (c.title or "").lower()
            or kw in (c.chat_type or "").lower()
            or any(kw in str((m or {}).get("content") or "").lower() for m in (c.messages or []))
        ]
        objs = matched[skip : skip + limit]
    else:
        objs = await chat_service.get_by_user(current_user.id, skip=skip, limit=limit, filters={}, sort=sort)
    return SuccessResponse(
        message="Chats retrieved successfully",
        data=[obj.model_dump() for obj in objs],
    )


# Public read-only shared chat viewer (MUST be declared before /{id} route!)
@router.get("/shared/{share_id}", response_model=SuccessResponse)
async def get_shared_chat(share_id: str):
    if not share_id or len(share_id) < 8:
        raise HTTPException(status_code=404, detail="Shared chat not found")
    coll = chat_repo._get_collection()
    raw = await coll.find_one({"share_id": share_id, "is_shared": True})
    if not raw:
        raise HTTPException(status_code=404, detail="Shared chat not found or link revoked")
    from app.models.chat import ChatInDB
    chat = ChatInDB(**raw)
    safe_messages = [
        {
            "id": m.get("id") or f"msg-{i}",
            "role": m.get("role"),
            "content": m.get("content"),
            "citations": m.get("citations") or [],
            "topics": m.get("topics") or [],
            "grounded": bool(m.get("grounded", False)),
            "timestamp": m.get("timestamp"),
        }
        for i, m in enumerate(chat.messages or [])
    ]
    return SuccessResponse(
        message="Shared chat retrieved successfully",
        data={
            "share_id": chat.share_id,
            "title": chat.title,
            "chat_type": chat.chat_type,
            "language": getattr(chat, "language", "English"),
            "topics": getattr(chat, "topics", []),
            "messages": safe_messages,
            "shared_at": chat.shared_at.isoformat() if chat.shared_at else None,
            "updated_at": chat.updated_at.isoformat() if chat.updated_at else None,
        },
    )


@router.get("/{id}", response_model=SuccessResponse)
async def get_chat(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await chat_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Chat not found")
    return SuccessResponse(message="Chat retrieved successfully", data=obj.model_dump())


@router.get("/{id}/messages", response_model=SuccessResponse)
async def get_chat_messages(
    id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user: UserInDB = Depends(get_current_user),
):
    obj = await chat_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Chat not found")
    msgs = obj.messages or []
    total = len(msgs)
    return SuccessResponse(
        message="Messages retrieved successfully",
        data={"items": msgs[skip : skip + limit], "total": total, "skip": skip, "limit": limit},
    )


@router.get("/{id}/export")
async def export_chat(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await chat_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Chat not found")
    payload = obj.model_dump(mode="json")
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="chat-{id}.json"'},
    )


@router.post("/{id}/share", response_model=SuccessResponse)
async def share_chat(id: str, current_user: UserInDB = Depends(get_current_user)):
    chat = await chat_service.get_by_id(id, current_user.id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    share_id = chat.share_id or secrets.token_urlsafe(16)
    now = datetime.now(timezone.utc)
    updated = await chat_service.update(
        id,
        current_user.id,
        {"is_shared": True, "share_id": share_id, "shared_at": now},
    )
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to enable share link")
    return SuccessResponse(
        message="Share link enabled",
        data={
            "is_shared": True,
            "share_id": share_id,
            "share_url": f"/shared/{share_id}",
        },
    )


@router.delete("/{id}/share", response_model=SuccessResponse)
async def revoke_chat_share(id: str, current_user: UserInDB = Depends(get_current_user)):
    chat = await chat_service.get_by_id(id, current_user.id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    await chat_service.update(
        id,
        current_user.id,
        {"is_shared": False, "share_id": None, "shared_at": None},
    )
    return SuccessResponse(message="Share link revoked", data={"is_shared": False, "share_id": None})


@router.patch("/{id}", response_model=SuccessResponse)
async def update_chat_partial(
    id: str,
    update_in: ChatUpdateRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    update_data = update_in.model_dump(exclude_unset=True)
    if not update_data:
        existing = await chat_service.get_by_id(id, current_user.id)
        if not existing:
            raise HTTPException(status_code=404, detail="Chat not found")
        return SuccessResponse(message="Chat unchanged", data=existing.model_dump())
    if "title" in update_data and update_data["title"] is not None:
        update_data["title"] = strip_dangerous_html(update_data["title"]).strip()[:200] or "Chat"
    if "document_ids" in update_data and update_data["document_ids"] is not None:
        owned_ids, _, _ = await _filter_owned_doc_ids(update_data["document_ids"], current_user.id)
        update_data["document_ids"] = owned_ids
    updated_obj = await chat_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Chat not found or update failed")
    return SuccessResponse(message="Chat updated successfully", data=updated_obj.model_dump())


@router.post("/{id}/continue", response_model=SuccessResponse)
async def continue_chat(id: str, current_user: UserInDB = Depends(get_current_user)):
    chat = await chat_service.get_by_id(id, current_user.id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    return SuccessResponse(message="Chat ready to continue", data=chat.model_dump())


@router.post("/{id}/messages", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def send_message(
    request: Request,
    id: str,
    payload: MessageRequest,
    idempotency_header: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    current_user: UserInDB = Depends(get_current_user),
):
    lock = _get_session_lock(id)
    async with lock:
        chat = await chat_service.get_by_id(id, current_user.id)
        if not chat:
            raise HTTPException(status_code=404, detail="Chat not found")

        idem_key = payload.idempotency_key or idempotency_header
        existing_reply = _find_idempotent_turn(chat.messages or [], idem_key)
        if existing_reply is not None:
            return SuccessResponse(
                message="Duplicate message deduplicated",
                data={
                    "response": existing_reply.get("content", ""),
                    "citations": existing_reply.get("citations") or [],
                    "topics": existing_reply.get("topics") or [],
                    "grounded": bool(existing_reply.get("grounded", False)),
                    "deduplicated": True,
                },
            )

        prefs = await load_user_ai_preferences(current_user.id)
        eff_language = payload.language or prefs.get("preferred_language") or getattr(chat, "language", None) or "English"
        raw_doc_ids = payload.document_ids if payload.document_ids is not None else (chat.document_ids or [])
        owned_ids, doc_names, doc_name_map = await _filter_owned_doc_ids(raw_doc_ids, current_user.id)

        context_chunks = await _retrieve_context(payload.message, current_user.id, owned_ids)
        citations = _build_citations(context_chunks, doc_name_map)
        grounded = len(citations) > 0
        history = chat.messages or []

        response_text = await ai_generator.generate_chat_response(
            query=payload.message,
            context_chunks=context_chunks,
            chat_history=history,
            language=eff_language,
            images=payload.images,
            doc_names=doc_names,
            prefs=prefs,
        )
        topics = await ai_generator.extract_response_topics(response_text)

        now_iso = datetime.now(timezone.utc).isoformat()
        user_msg = {
            "id": f"u-{uuid.uuid4().hex[:12]}",
            "role": "user",
            "content": payload.message,
            "timestamp": now_iso,
            "idempotency_key": idem_key,
        }
        assistant_msg = {
            "id": f"a-{uuid.uuid4().hex[:12]}",
            "role": "assistant",
            "content": response_text,
            "citations": citations,
            "topics": topics,
            "grounded": grounded,
            "timestamp": now_iso,
        }
        new_messages = history + [user_msg, assistant_msg]

        await _persist_chat_turn(
            chat_id=id,
            user_id=current_user.id,
            new_messages=new_messages,
            user_msg=user_msg,
            assistant_msg=assistant_msg,
            topics=topics,
            citations=citations,
            grounded=grounded,
            language=eff_language,
        )

        return SuccessResponse(
            message="Message processed",
            data={
                "response": response_text,
                "citations": citations,
                "topics": topics,
                "grounded": grounded,
                "user_message": user_msg,
                "assistant_message": assistant_msg,
            },
        )


@router.post("/{id}/regenerate", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def regenerate_last_message(
    request: Request,
    id: str,
    payload: Optional[RegenerateRequest] = None,
    current_user: UserInDB = Depends(get_current_user),
):
    lock = _get_session_lock(id)
    async with lock:
        chat = await chat_service.get_by_id(id, current_user.id)
        if not chat:
            raise HTTPException(status_code=404, detail="Chat not found")
        msgs = list(chat.messages or [])
        last_user_idx = next((i for i in range(len(msgs) - 1, -1, -1) if msgs[i].get("role") == "user"), None)
        if last_user_idx is None:
            raise HTTPException(status_code=400, detail="No user message found to regenerate")

        user_msg = msgs[last_user_idx]
        user_query = str(user_msg.get("content") or "").strip()
        prior_history = msgs[:last_user_idx]

        prefs = await load_user_ai_preferences(current_user.id)
        req_lang = payload.language if payload else None
        req_docs = payload.document_ids if payload else None
        eff_language = req_lang or prefs.get("preferred_language") or getattr(chat, "language", None) or "English"

        raw_doc_ids = req_docs if req_docs is not None else (chat.document_ids or [])
        owned_ids, doc_names, doc_name_map = await _filter_owned_doc_ids(raw_doc_ids, current_user.id)
        context_chunks = await _retrieve_context(user_query, current_user.id, owned_ids)
        citations = _build_citations(context_chunks, doc_name_map)
        grounded = len(citations) > 0

        response_text = await ai_generator.generate_chat_response(
            query=user_query,
            context_chunks=context_chunks,
            chat_history=prior_history,
            language=eff_language,
            doc_names=doc_names,
            prefs=prefs,
        )
        topics = await ai_generator.extract_response_topics(response_text)

        assistant_msg = {
            "id": f"a-{uuid.uuid4().hex[:12]}",
            "role": "assistant",
            "content": response_text,
            "citations": citations,
            "topics": topics,
            "grounded": grounded,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "regenerated": True,
        }
        # Keep the original user message intact without duplicating it!
        new_messages = prior_history + [user_msg, assistant_msg]

        await _persist_chat_turn(
            chat_id=id,
            user_id=current_user.id,
            new_messages=new_messages,
            user_msg=user_msg,
            assistant_msg=assistant_msg,
            topics=topics,
            citations=citations,
            grounded=grounded,
            language=eff_language,
            save_individual_docs=False,
        )
        try:
            await chat_message_repo.create(
                ChatMessageBase(
                    chat_id=id,
                    user_id=current_user.id,
                    role="assistant",
                    content=response_text,
                    citations=citations,
                    topics=topics,
                    grounded=grounded,
                ),
                user_id=current_user.id,
            )
        except Exception as exc:
            logger.warning(f"chat_messages regenerate log warning: {exc}")

        return SuccessResponse(
            message="Response regenerated",
            data={
                "response": response_text,
                "citations": citations,
                "topics": topics,
                "grounded": grounded,
                "assistant_message": assistant_msg,
                "messages": new_messages,
            },
        )


@router.post("/{id}/messages/stream")
@limiter.limit("30/minute")
async def send_message_stream(
    request: Request,
    id: str,
    payload: MessageRequest,
    idempotency_header: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    current_user: UserInDB = Depends(get_current_user),
):
    chat = await chat_service.get_by_id(id, current_user.id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")

    idem_key = payload.idempotency_key or idempotency_header
    existing_reply = _find_idempotent_turn(chat.messages or [], idem_key)

    prefs = await load_user_ai_preferences(current_user.id)
    eff_language = payload.language or prefs.get("preferred_language") or getattr(chat, "language", None) or "English"
    raw_doc_ids = payload.document_ids if payload.document_ids is not None else (chat.document_ids or [])
    owned_ids, doc_names, doc_name_map = await _filter_owned_doc_ids(raw_doc_ids, current_user.id)

    context_chunks = await _retrieve_context(payload.message, current_user.id, owned_ids)
    citations = _build_citations(context_chunks, doc_name_map)
    grounded = len(citations) > 0

    async def event_generator():
        if existing_reply is not None:
            yield str(existing_reply.get("content") or "")
            return

        lock = _get_session_lock(id)
        async with lock:
            latest_chat = await chat_service.get_by_id(id, current_user.id)
            history = list(latest_chat.messages if latest_chat else (chat.messages or []))
            dup = _find_idempotent_turn(history, idem_key)
            if dup is not None:
                yield str(dup.get("content") or "")
                return

            full_response = ""
            completed = False
            try:
                async for chunk in ai_generator.generate_chat_stream(
                    query=payload.message,
                    context_chunks=context_chunks,
                    chat_history=history,
                    language=eff_language,
                    images=payload.images,
                    doc_names=doc_names,
                    prefs=prefs,
                ):
                    if chunk:
                        full_response += chunk
                        yield chunk
                completed = True
            except asyncio.CancelledError:
                logger.info(f"Chat stream cancelled by client for chat={id}; skipping incomplete turn persistence")
                raise
            except Exception as exc:
                logger.warning(f"Chat stream failed mid-stream for chat={id}: {exc}")
                return

            if completed and full_response.strip():
                topics = await ai_generator.extract_response_topics(full_response)
                now_iso = datetime.now(timezone.utc).isoformat()
                user_msg = {
                    "id": f"u-{uuid.uuid4().hex[:12]}",
                    "role": "user",
                    "content": payload.message,
                    "timestamp": now_iso,
                    "idempotency_key": idem_key,
                }
                assistant_msg = {
                    "id": f"a-{uuid.uuid4().hex[:12]}",
                    "role": "assistant",
                    "content": full_response,
                    "citations": citations,
                    "topics": topics,
                    "grounded": grounded,
                    "timestamp": now_iso,
                }
                new_messages = history + [user_msg, assistant_msg]
                await _persist_chat_turn(
                    chat_id=id,
                    user_id=current_user.id,
                    new_messages=new_messages,
                    user_msg=user_msg,
                    assistant_msg=assistant_msg,
                    topics=topics,
                    citations=citations,
                    grounded=grounded,
                    language=eff_language,
                )

    return StreamingResponse(event_generator(), media_type="text/plain")


@router.delete("/{id}", response_model=SuccessResponse)
async def delete_chat(id: str, current_user: UserInDB = Depends(get_current_user)):
    success = await chat_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Chat not found or delete failed")
    try:
        coll = chat_message_repo._get_collection()
        await coll.delete_many({"chat_id": id, "user_id": current_user.id})
    except Exception:
        pass
    return SuccessResponse(message="Chat deleted successfully")
