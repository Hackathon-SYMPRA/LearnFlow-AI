import json
import logging
import os
import re
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request
from pydantic import BaseModel, Field

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.limiter import limiter
from app.models.user import UserInDB
from app.repositories.document import document_repo
from app.schemas.response import SuccessResponse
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
    topic: Optional[str] = None
    note_type: str = "Summary Notes"

class TeacherChatRequest(BaseModel):
    query: str
    mode: str = "Beginner"
    language: str = "English"
    chat_history: Optional[List[ChatMessage]] = None

class GenerateQuizRequest(BaseModel):
    topic_query: str
    difficulty: str = "Medium"
    num_questions: int = Field(5, ge=1, le=50)

class GenerateFlashcardsRequest(BaseModel):
    topic_query: str = "main concepts"
    document_id: Optional[str] = None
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
                    "ocr_status": "Completed" if file_type.lower() in {"png", "jpg", "jpeg"} else "Not Needed",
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
    if request.document_id:
        doc = await _get_owned_doc(request.document_id, current_user.id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        doc_ids = [request.document_id]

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

@router.post("/generate/notes", response_model=SuccessResponse)
async def generate_notes(
    request: GenerateNotesRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    if request.topic and not request.document_id:
        notes_text = await ai_generator.generate_notes_for_topic(request.topic, request.note_type)
        return SuccessResponse(message="Notes generated successfully", data={"notes": notes_text})

    if not request.document_id:
        raise HTTPException(status_code=400, detail="Either a document_id or a topic must be provided.")

    doc = await _get_owned_doc(request.document_id, current_user.id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    context_chunks = await rag_service.similarity_search_async(
        "main concepts and topics",
        current_user.id,
        top_k=15,
        document_ids=[request.document_id]
    )
    
    if not context_chunks:
        if doc.storage_path and os.path.exists(doc.storage_path):
            try:
                extracted_text = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
                if extracted_text and extracted_text.strip():
                    context_chunks = [{"content": extracted_text[:8000], "metadata": {"document_id": request.document_id}}]
            except Exception as e:
                logger.warning(f"Failed disk extraction for doc {request.document_id}: {e}")
                
        if not context_chunks:
            raw_title = doc.original_name or doc.file_name or "Study Topic"
            clean_title = re.sub(r'\.[^/.]+$', '', raw_title)
            clean_title = re.sub(r'[-_]', ' ', clean_title)
            notes_text = await ai_generator.generate_notes_for_topic(clean_title, request.note_type)
            return SuccessResponse(message="Notes generated successfully", data={"notes": notes_text})
        
    notes_text = await ai_generator.generate_notes(context_chunks, request.note_type)
    return SuccessResponse(message="Notes generated successfully", data={"notes": notes_text})

class GenerateMindMapRequest(BaseModel):
    document_id: str

@router.post("/generate/mindmap", response_model=SuccessResponse)
async def generate_mindmap(
    request: GenerateMindMapRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    doc = await _get_owned_doc(request.document_id, current_user.id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    context_chunks = await rag_service.similarity_search_async(
        "main concepts and topics",
        current_user.id,
        top_k=15,
        document_ids=[request.document_id]
    )
    
    doc_title = doc.original_name or doc.file_name or "Study Material"
    if not context_chunks and doc.storage_path and os.path.exists(doc.storage_path):
        try:
            extracted_text = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
            if extracted_text and extracted_text.strip():
                context_chunks = [{"content": extracted_text[:8000], "metadata": {"document_id": request.document_id}}]
        except Exception as e:
            logger.warning(f"Failed doc retrieval / extraction for mindmap {request.document_id}: {e}")
    
    if not context_chunks:
        clean_title = re.sub(r'\.[^/.]+$', '', doc_title)
        clean_title = re.sub(r'[-_]', ' ', clean_title)
        context_chunks = [{"content": f"Study Material Title: {clean_title}. Generate a comprehensive mind map structure covering core concepts, main branches, definitions, and key topics for {clean_title}.", "metadata": {"document_id": request.document_id}}]
        
    mindmap_json_str = await ai_generator.generate_mindmap(context_chunks, topic_name=doc_title)
    
    try:
        clean_json = re.sub(r'```json\s*', '', mindmap_json_str, flags=re.IGNORECASE)
        clean_json = re.sub(r'```\s*$', '', clean_json, flags=re.IGNORECASE).strip()
        mindmap_data = json.loads(clean_json)
    except Exception as e:
        logger.warning(f"Failed to parse mindmap JSON: {e}")
        mindmap_data = mindmap_json_str
        
    return SuccessResponse(message="Mind Map generated successfully", data={"mindmap": mindmap_data})

@router.post("/chat/teacher", response_model=SuccessResponse)
async def chat_teacher(
    request: TeacherChatRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    context_chunks = await rag_service.similarity_search_async(request.query, current_user.id, top_k=5)
    history_dicts = [msg.model_dump() for msg in request.chat_history] if request.chat_history else None
    response_text = await ai_generator.generate_teacher_response(request.query, context_chunks, request.mode, history_dicts, request.language)
    return SuccessResponse(message="Teacher response generated successfully", data={"response": response_text})

class MockTestRequest(BaseModel):
    document_id: str
    language: str = "English"
    chat_history: Optional[List[ChatMessage]] = None

class MockTestEvaluateRequest(BaseModel):
    document_id: str
    language: str = "English"
    user_answer: str
    chat_history: Optional[List[ChatMessage]] = None

@router.post("/mock-test/question", response_model=SuccessResponse)
async def generate_mock_test_question(
    request: MockTestRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    doc = await _get_owned_doc(request.document_id, current_user.id) if request.document_id else None
    doc_ids = [request.document_id] if doc else None

    context_chunks = await rag_service.similarity_search_async(
        "main concepts and topics", current_user.id, top_k=15, document_ids=doc_ids
    )
    
    if not context_chunks and doc and doc.storage_path and os.path.exists(doc.storage_path):
        try:
            extracted_text = await document_processor.extract_text_async(doc.storage_path, doc.file_type)
            if extracted_text and extracted_text.strip():
                context_chunks = [{"content": extracted_text[:8000], "metadata": {"document_id": request.document_id}}]
        except Exception as e:
            logger.warning(f"Failed disk extraction for mock test doc {request.document_id}: {e}")

    if not context_chunks:
        context_chunks = await rag_service.similarity_search_async("main concepts and topics", current_user.id, top_k=15)
        
    if not context_chunks:
        context_chunks = [{"content": "General study document covering fundamental concepts, definitions, and problem-solving techniques.", "metadata": {"document_id": doc.id if doc else "General"}}]
        
    history_dicts = [msg.model_dump() for msg in request.chat_history] if request.chat_history else None
    question = await ai_generator.generate_mock_test_question(context_chunks, request.language, history_dicts)
    return SuccessResponse(message="Question generated successfully", data={"response": question})

@router.post("/mock-test/evaluate", response_model=SuccessResponse)
async def evaluate_mock_test_answer(
    request: MockTestEvaluateRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    doc = await _get_owned_doc(request.document_id, current_user.id) if request.document_id else None
    doc_ids = [request.document_id] if doc else None

    context_chunks = await rag_service.similarity_search_async(
        request.user_answer, current_user.id, top_k=10, document_ids=doc_ids
    )
    if not context_chunks:
        context_chunks = await rag_service.similarity_search_async("main concepts and topics", current_user.id, top_k=10)
    if not context_chunks:
        context_chunks = [{"content": "General study document covering fundamental concepts.", "metadata": {"document_id": doc.id if doc else "General"}}]
        
    history_dicts = [msg.model_dump() for msg in request.chat_history] if request.chat_history else None
    evaluation = await ai_generator.evaluate_mock_test_answer(request.user_answer, context_chunks, request.language, history_dicts)
    return SuccessResponse(message="Answer evaluated successfully", data={"response": evaluation})

@router.post("/agent/intent", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def get_agent_intent(
    request: Request,
    body: AgentIntentRequest,
    current_user: UserInDB = Depends(get_current_user)
):
    intent_data = await agent_parser.parse_intent(body.transcript, body.current_page)
    return SuccessResponse(message="Intent parsed successfully", data=intent_data)
