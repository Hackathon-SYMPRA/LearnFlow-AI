import json
import os
import re
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from app.api.deps import get_current_user
from app.models.user import UserInDB
from app.schemas.response import SuccessResponse
from app.models.quiz import QuizBase
from app.services.quiz import quiz_service
from app.services.ai.rag_service import rag_service
from app.services.ai.generator import ai_generator
from app.repositories.document import document_repo
from app.services.ai.document_processor import document_processor

router = APIRouter()

class QuizUpdate(BaseModel):
    title: Optional[str] = None
    topic: Optional[str] = None
    difficulty: Optional[str] = None
    score: Optional[int] = None
    percentage: Optional[float] = None
    duration: Optional[int] = None
    answers: Optional[Dict[str, Any]] = None

class QuizAttemptRequest(BaseModel):
    answers: Dict[str, Any] = {}
    score: int = Field(..., ge=0)
    percentage: float = Field(..., ge=0.0, le=100.0)
    duration: Optional[int] = Field(None, ge=0)

@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_quiz(
    obj_in: QuizBase,
    current_user: UserInDB = Depends(get_current_user)
):
    obj = await quiz_service.create(obj_in, current_user.id)
    return SuccessResponse(message="Quiz created successfully", data=obj.model_dump())

@router.get("/", response_model=SuccessResponse)
async def get_all_quizs(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    sort_by: Optional[str] = Query(None, description="Field to sort by (e.g. created_date)"),
    order: Optional[int] = Query(-1, description="1 for ascending, -1 for descending"),
    current_user: UserInDB = Depends(get_current_user)
):
    filters = {}
    sort = [(sort_by, order)] if sort_by else [("created_date", -1)]
    objs = await quiz_service.get_by_user(current_user.id, skip=skip, limit=limit, filters=filters, sort=sort)
    return SuccessResponse(
        message="Quizzes retrieved successfully",
        data=[obj.model_dump() for obj in objs]
    )

@router.get("/{id}", response_model=SuccessResponse)
async def get_quiz(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await quiz_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Quiz not found")
    return SuccessResponse(message="Quiz retrieved successfully", data=obj.model_dump())

@router.put("/{id}", response_model=SuccessResponse)
async def update_quiz(
    id: str,
    update_in: QuizUpdate,
    current_user: UserInDB = Depends(get_current_user)
):
    update_data = update_in.model_dump(exclude_unset=True)
    updated_obj = await quiz_service.update(id, current_user.id, update_data)
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Quiz not found or update failed")
    return SuccessResponse(message="Quiz updated successfully", data=updated_obj.model_dump())

@router.post("/{id}/attempts", response_model=SuccessResponse)
async def submit_quiz_attempt(
    id: str,
    attempt: QuizAttemptRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    updated_obj = await quiz_service.update(
        id,
        current_user.id,
        {
            "answers": attempt.answers,
            "score": attempt.score,
            "percentage": attempt.percentage,
            "duration": attempt.duration,
        },
    )
    if not updated_obj:
        raise HTTPException(status_code=404, detail="Quiz not found")
    return SuccessResponse(message="Quiz attempt saved successfully", data=updated_obj.model_dump())

@router.get("/{id}/attempts", response_model=SuccessResponse)
async def list_quiz_attempts(id: str, current_user: UserInDB = Depends(get_current_user)):
    obj = await quiz_service.get_by_id(id, current_user.id)
    if not obj:
        raise HTTPException(status_code=404, detail="Quiz not found")
    attempt_data = (
        [{"score": obj.score, "percentage": obj.percentage, "duration": obj.duration, "answers": obj.answers}]
        if obj.score is not None
        else []
    )
    return SuccessResponse(message="Quiz attempts retrieved", data=attempt_data)

@router.delete("/{id}", response_model=SuccessResponse)
async def delete_quiz(id: str, current_user: UserInDB = Depends(get_current_user)):
    success = await quiz_service.delete(id, current_user.id)
    if not success:
        raise HTTPException(status_code=404, detail="Quiz not found or delete failed")
    return SuccessResponse(message="Quiz deleted successfully")

class QuizGenerateRequest(BaseModel):
    difficulty: str = "Medium"
    num_questions: int = Field(5, ge=1, le=50)
    document_ids: Optional[List[str]] = None
    subject: Optional[str] = None
    topic: Optional[str] = None
    questionTypes: Optional[List[str]] = None

    @model_validator(mode='before')
    @classmethod
    def check_aliases(cls, values: Any) -> Any:
        if isinstance(values, dict):
            if "documentIds" in values and "document_ids" not in values:
                values["document_ids"] = values["documentIds"]
            if "questionCount" in values and "num_questions" not in values:
                values["num_questions"] = values["questionCount"]
        return values

def clean_json_text(text: str) -> str:
    text = text.strip()
    if "```" in text:
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if match:
            return match.group(1).strip()
    return text

@router.post("/generate", response_model=SuccessResponse)
async def generate_quiz_endpoint(
    req: QuizGenerateRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    doc_ids = [d for d in (req.document_ids or []) if d]
    owned_doc_ids: List[str] = []
    doc_name = req.topic or req.subject or "Study Material"

    for did in doc_ids:
        doc = await document_repo.get_by_id(did)
        if doc and doc.user_id == current_user.id:
            owned_doc_ids.append(did)
            if doc_name == "Study Material":
                doc_name = doc.original_name or doc.file_name or doc_name

    query_text = req.topic or "main concepts and topics"
    context_chunks = await rag_service.similarity_search_async(
        query_text,
        user_id=current_user.id,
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
        context_chunks = [{"content": f"Study material for subject: {clean_topic}. Main concepts, definitions, protocols, mechanisms, and key theoretical rules.", "metadata": {"document_id": owned_doc_ids[0] if owned_doc_ids else "General"}}]
        
    raw_response = await ai_generator.generate_quiz(context_chunks, req.difficulty, req.num_questions)
    
    cleaned = clean_json_text(raw_response)
    try:
        data = json.loads(cleaned)
    except Exception:
        data = raw_response

    if isinstance(data, list) and data:
        quiz_record = QuizBase(
            user_id=current_user.id,
            subject_id=req.subject,
            title=clean_topic,
            topic=req.topic or clean_topic,
            difficulty=req.difficulty,
            total_questions=len(data),
            questions=data,
        )
        saved_quiz = await quiz_service.create(quiz_record, current_user.id)
        return SuccessResponse(
            message="Quiz generated",
            data={"quiz_id": saved_quiz.id, "questions": data}
        )
        
    return SuccessResponse(message="Quiz generated", data=data)
