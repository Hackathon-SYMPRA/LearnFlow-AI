import json
import os
import re
from datetime import datetime, timezone
from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from app.api.deps import get_current_user
from app.models.user import UserInDB
from app.schemas.response import SuccessResponse
from app.models.flashcard import FlashcardBase
from app.services.flashcard import flashcard_service
from app.services.ai.rag_service import rag_service
from app.services.ai.generator import ai_generator
from app.repositories.document import document_repo
from app.services.ai.document_processor import document_processor

router = APIRouter()

class FlashcardUpdate(BaseModel):
    subject_id: Optional[str] = None
    question: Optional[str] = None
    answer: Optional[str] = None
    difficulty: Optional[str] = None
    is_bookmarked: Optional[bool] = None

@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_flashcard(
    obj_in: FlashcardBase,
    current_user: UserInDB = Depends(get_current_user)
):
    obj = await flashcard_service.create(obj_in, current_user.id)
    return SuccessResponse(message="Flashcard created successfully", data=obj.model_dump())

@router.get("/", response_model=SuccessResponse)
async def get_all_flashcards(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    sort_by: Optional[str] = Query(None, description="Field to sort by (e.g. created_date)"),
    order: Optional[int] = Query(-1, description="1 for ascending, -1 for descending"),
    current_user: UserInDB = Depends(get_current_user)
):
    filters = {}
    sort = [(sort_by, order)] if sort_by else [("created_date", -1)]
    objs = await flashcard_service.get_by_user(current_user.id, skip=skip, limit=limit, filters=filters, sort=sort)
    return SuccessResponse(
        message="Flashcards retrieved successfully",
        data=[obj.model_dump() for obj in objs]
    )

@router.get("/{id}", response_model=SuccessResponse)
async def get_flashcard(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await flashcard_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Flashcard not found")
    return SuccessResponse(message="Flashcard retrieved successfully", data=obj.model_dump())

@router.put("/{id}", response_model=SuccessResponse)
async def update_flashcard(
    id: str,
    update_in: FlashcardUpdate,
    current_user: UserInDB = Depends(get_current_user)
):
    update_data = update_in.model_dump(exclude_unset=True)
    updated_obj = await flashcard_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Flashcard not found or update failed")
    return SuccessResponse(message="Flashcard updated successfully", data=updated_obj.model_dump())

@router.post("/{id}/review", response_model=SuccessResponse)
async def review_flashcard(id: str, current_user: UserInDB = Depends(get_current_user)):
    card = await flashcard_service.get_by_id(id, current_user.id)
    if not card:
        raise HTTPException(status_code=404, detail="Flashcard not found")
    updated = await flashcard_service.update(
        id,
        current_user.id,
        {"review_count": (card.review_count or 0) + 1, "last_reviewed": datetime.now(timezone.utc)},
    )
    return SuccessResponse(message="Flashcard review recorded", data=updated.model_dump())

@router.delete("/{id}", response_model=SuccessResponse)
async def delete_flashcard(id: str, current_user: UserInDB = Depends(get_current_user)):
    success = await flashcard_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Flashcard not found or delete failed")
    return SuccessResponse(message="Flashcard deleted successfully")

class FlashcardGenerateRequest(BaseModel):
    num_flashcards: int = Field(5, ge=1, le=50)
    document_ids: Optional[List[str]] = None

    @model_validator(mode='before')
    @classmethod
    def check_aliases(cls, values: Any) -> Any:
        if isinstance(values, dict):
            if "documentIds" in values and "document_ids" not in values:
                values["document_ids"] = values["documentIds"]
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

@router.post("/generate", response_model=SuccessResponse)
async def generate_flashcards_endpoint(
    req: FlashcardGenerateRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    doc_ids = [d for d in (req.document_ids or []) if d]
    owned_doc_ids: List[str] = []
    doc_name = "Study Material"

    for did in doc_ids:
        doc = await document_repo.get_by_id(did)
        if doc and doc.user_id == current_user.id:
            owned_doc_ids.append(did)
            if doc_name == "Study Material":
                doc_name = doc.original_name or doc.file_name or doc_name

    context_chunks = await rag_service.similarity_search_async(
        "main concepts and definitions",
        current_user.id,
        top_k=15,
        document_ids=owned_doc_ids or None
    )
    
    if not context_chunks and owned_doc_ids:
        doc = await document_repo.get_by_id(owned_doc_ids[0])
        if doc and doc.user_id == current_user.id and doc.storage_path and os.path.exists(doc.storage_path):
            try:
                extracted_text = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
                if extracted_text and extracted_text.strip():
                    context_chunks = [{"content": extracted_text[:8000], "metadata": {"document_id": owned_doc_ids[0]}}]
            except Exception:
                pass

    clean_topic = re.sub(r'\.[^/.]+$', '', doc_name)
    clean_topic = re.sub(r'[-_]', ' ', clean_topic)
    
    if not context_chunks:
        context_chunks = [{"content": f"Study material for subject: {clean_topic}. Essential terminology, definitions, and key concepts.", "metadata": {"document_id": owned_doc_ids[0] if owned_doc_ids else "General"}}]

    raw_response = await ai_generator.generate_flashcards(context_chunks, req.num_flashcards)
    
    cleaned = clean_json_text(raw_response)
    try:
        data = json.loads(cleaned)
        flashcards_data = data.get("flashcards", data) if isinstance(data, dict) else data
    except Exception:
        flashcards_data = raw_response

    saved_cards = []
    if isinstance(flashcards_data, list):
        for item in flashcards_data:
            if not isinstance(item, dict):
                continue
            q = item.get("question") or item.get("front")
            a = item.get("answer") or item.get("back")
            if not q or not a:
                continue
            fc = FlashcardBase(
                user_id=current_user.id,
                document_id=owned_doc_ids[0] if owned_doc_ids else None,
                question=str(q),
                answer=str(a),
                difficulty=str(item.get("difficulty") or "Medium"),
            )
            created = await flashcard_service.create(fc, current_user.id)
            card_dict = created.model_dump()
            card_dict["front"] = card_dict["question"]
            card_dict["back"] = card_dict["answer"]
            card_dict["subject"] = item.get("subject") or clean_topic
            saved_cards.append(card_dict)

    return SuccessResponse(
        message="Flashcards generated successfully",
        data={"flashcards": saved_cards if saved_cards else flashcards_data}
    )
