import json
from typing import List, Optional, Any
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, model_validator
from app.api.deps import get_current_user
from app.models.user import UserInDB
from app.schemas.response import SuccessResponse
from app.models.chat import ChatBase
from app.services.chat import chat_service
from app.services.ai.generator import ai_generator
from app.services.ai.rag_service import rag_service
from app.repositories.document import document_repo

router = APIRouter()

class ChatCreateRequest(BaseModel):
    title: Optional[str] = "New Chat"
    documentIds: Optional[List[str]] = []
    chat_type: Optional[str] = "General"

class ChatUpdateRequest(BaseModel):
    title: Optional[str] = None
    messages: Optional[List[dict]] = None
    document_ids: Optional[List[str]] = None
    chat_type: Optional[str] = None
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

async def _filter_owned_doc_ids(doc_ids: Optional[List[str]], user_id: str) -> tuple[List[str], List[str]]:
    owned_ids: List[str] = []
    doc_names: List[str] = []
    if not doc_ids:
        return owned_ids, doc_names
    for did in doc_ids:
        if not did:
            continue
        d = await document_repo.get_by_id(did)
        if d and d.user_id == user_id:
            owned_ids.append(did)
            doc_names.append(d.original_name)
    return owned_ids, doc_names

@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_chat(
    obj_in: ChatCreateRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    owned_ids, _ = await _filter_owned_doc_ids(obj_in.documentIds, current_user.id)
    chat_base = ChatBase(
        user_id=current_user.id,
        title=obj_in.title or "New Chat",
        document_ids=owned_ids,
        chat_type=obj_in.chat_type or "General"
    )
    obj = await chat_service.create(chat_base, current_user.id)
    return SuccessResponse(message="Chat created successfully", data=obj.model_dump())

@router.get("/", response_model=SuccessResponse)
async def get_all_chats(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    sort_by: Optional[str] = Query(None, description="Field to sort by (e.g. created_at)"),
    order: Optional[int] = Query(-1, description="1 for ascending, -1 for descending"),
    current_user: UserInDB = Depends(get_current_user)
):
    filters = {}
    sort = [(sort_by, order)] if sort_by else [("updated_at", -1)]
    objs = await chat_service.get_by_user(current_user.id, skip=skip, limit=limit, filters=filters, sort=sort)
    return SuccessResponse(
        message="Chats retrieved successfully",
        data=[obj.model_dump() for obj in objs]
    )

@router.get("/{id}", response_model=SuccessResponse)
async def get_chat(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await chat_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Chat not found")
    return SuccessResponse(message="Chat retrieved successfully", data=obj.model_dump())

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

@router.patch("/{id}", response_model=SuccessResponse)
async def update_chat_partial(
    id: str,
    update_in: ChatUpdateRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    update_data = update_in.model_dump(exclude_unset=True)
    if "document_ids" in update_data and update_data["document_ids"] is not None:
        owned_ids, _ = await _filter_owned_doc_ids(update_data["document_ids"], current_user.id)
        update_data["document_ids"] = owned_ids
    updated_obj = await chat_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Chat not found or update failed")
    return SuccessResponse(message="Chat updated successfully", data=updated_obj.model_dump())

class MessageRequest(BaseModel):
    message: str
    language: Optional[str] = "English"
    images: Optional[List[str]] = None

@router.post("/{id}/continue", response_model=SuccessResponse)
async def continue_chat(id: str, current_user: UserInDB = Depends(get_current_user)):
    chat = await chat_service.get_by_id(id, current_user.id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    return SuccessResponse(message="Chat ready to continue", data=chat.model_dump())

@router.post("/{id}/messages", response_model=SuccessResponse)
async def send_message(
    id: str,
    request: MessageRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    chat = await chat_service.get_by_id(id, current_user.id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    
    raw_doc_ids = chat.document_ids if hasattr(chat, "document_ids") else []
    owned_ids, doc_names = await _filter_owned_doc_ids(raw_doc_ids, current_user.id)

    context_chunks = await rag_service.similarity_search_async(
        request.message, current_user.id, top_k=5, document_ids=owned_ids or None
    )
    history = chat.messages or []
    response_text = await ai_generator.generate_chat_response(
        query=request.message,
        context_chunks=context_chunks,
        chat_history=history,
        language=request.language or "English",
        images=request.images,
        doc_names=doc_names
    )
    
    new_messages = history + [
        {"role": "user", "content": request.message},
        {"role": "assistant", "content": response_text}
    ]
    await chat_service.update(
        id,
        current_user.id,
        {"messages": new_messages, "total_questions": len([m for m in new_messages if m.get("role") == "user"])}
    )
    
    return SuccessResponse(message="Message processed", data={"response": response_text})

@router.post("/{id}/messages/stream")
async def send_message_stream(
    id: str,
    request: MessageRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    chat = await chat_service.get_by_id(id, current_user.id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    
    raw_doc_ids = chat.document_ids if hasattr(chat, "document_ids") else []
    owned_ids, doc_names = await _filter_owned_doc_ids(raw_doc_ids, current_user.id)

    context_chunks = await rag_service.similarity_search_async(
        request.message, current_user.id, top_k=5, document_ids=owned_ids or None
    )
    history = chat.messages or []
    
    user_msgs = history + [{"role": "user", "content": request.message}]
    await chat_service.update(id, current_user.id, {"messages": user_msgs})

    async def event_generator():
        full_response = ""
        async for chunk in ai_generator.generate_chat_stream(
            query=request.message,
            context_chunks=context_chunks,
            chat_history=history,
            language=request.language or "English",
            images=request.images,
            doc_names=doc_names
        ):
            if chunk:
                full_response += chunk
                yield chunk
        final_msgs = user_msgs + [{"role": "assistant", "content": full_response}]
        await chat_service.update(
            id,
            current_user.id,
            {"messages": final_msgs, "total_questions": len([m for m in final_msgs if m.get("role") == "user"])}
        )

    return StreamingResponse(event_generator(), media_type="text/plain")

@router.delete("/{id}", response_model=SuccessResponse)
async def delete_chat(id: str, current_user: UserInDB = Depends(get_current_user)):
    success = await chat_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Chat not found or delete failed")
    return SuccessResponse(message="Chat deleted successfully")
