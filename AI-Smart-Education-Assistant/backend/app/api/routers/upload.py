import os
from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.api.deps import get_current_user
from app.api.routers.ai import background_process_document
from app.core.config import settings
from app.core.limiter import limiter
from app.models.document import DocumentCreate, DocumentResponse, DocumentUpdate
from app.models.user import UserInDB
from app.repositories.document import document_repo
from app.schemas.response import SuccessResponse
from app.services.ai.rag_service import rag_service
from app.services.upload import upload_service

router = APIRouter()


class DuplicateDetectRequest(BaseModel):
    original_name: str
    file_size: Optional[int] = None


@router.post("/", response_model=SuccessResponse)
@limiter.limit("20/minute")
async def upload_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    subject: Optional[str] = Form(None),
    subject_id: Optional[str] = Form(None),
    current_user: UserInDB = Depends(get_current_user),
):
    existing_docs = await document_repo.get_by_user(current_user.id, limit=1000)
    used_bytes = sum(int(getattr(d, "file_size", 0) or 0) for d in existing_docs)

    upload_info = await upload_service.process_upload(file)
    new_size = int(upload_info["file_size"])
    if used_bytes + new_size > settings.USER_STORAGE_QUOTA_BYTES:
        if os.path.exists(upload_info["storage_path"]):
            try:
                os.remove(upload_info["storage_path"])
            except OSError:
                pass
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Storage quota of 5 GB exceeded. Delete existing files before uploading more.",
        )

    # Deduplicate by SHA-256 checksum per user so retries & re-uploads don't duplicate files/chunks
    sha256 = upload_info.get("sha256")
    dup_doc = next(
        (d for d in existing_docs if getattr(d, "sha256", None) == sha256 and getattr(d, "processing_status", "") != "Failed"),
        None,
    )
    if dup_doc:
        if os.path.exists(upload_info["storage_path"]):
            try:
                os.remove(upload_info["storage_path"])
            except OSError:
                pass
        payload = DocumentResponse(**dup_doc.model_dump()).model_dump()
        payload["duplicate"] = True
        return SuccessResponse(message="Duplicate document detected; returning existing record", data=payload)

    resolved_subject = subject_id or subject or getattr(current_user, "default_subject", None)
    doc_create = DocumentCreate(
        user_id=current_user.id,
        subject_id=resolved_subject,
        file_name=upload_info["file_name"],
        original_name=upload_info["original_name"],
        file_type=upload_info["file_type"],
        file_size=new_size,
        sha256=sha256,
        storage_path=upload_info["storage_path"],
    )

    doc = await document_repo.create(doc_create)
    doc_response = DocumentResponse(**doc.model_dump())

    metadata = {
        "document_id": str(doc.id),
        "user_id": str(current_user.id),
        "subject_id": resolved_subject or "",
        "document_name": doc.original_name,
    }

    background_tasks.add_task(
        background_process_document,
        upload_info["storage_path"],
        upload_info["file_type"],
        metadata,
    )

    return SuccessResponse(message="File uploaded successfully", data=doc_response.model_dump())


@router.get("/", response_model=SuccessResponse)
async def list_documents(current_user: UserInDB = Depends(get_current_user)):
    docs = await document_repo.get_by_user(current_user.id, limit=500)
    return SuccessResponse(
        message="Documents retrieved successfully",
        data=[DocumentResponse(**doc.model_dump()).model_dump() for doc in docs],
    )


@router.post("/detect-duplicate", response_model=SuccessResponse)
async def detect_duplicate(
    body: DuplicateDetectRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    docs = await document_repo.get_by_user(current_user.id, limit=500)
    matches = [
        DocumentResponse(**d.model_dump()).model_dump()
        for d in docs
        if d.original_name.lower() == body.original_name.lower()
        and (body.file_size is None or d.file_size == body.file_size)
    ]
    return SuccessResponse(
        message="Duplicate check completed",
        data={"is_duplicate": len(matches) > 0, "matches": matches},
    )


@router.get("/{id}", response_model=SuccessResponse)
async def get_document(id: str, current_user: UserInDB = Depends(get_current_user)):
    doc = await document_repo.get_by_id(id)
    if not doc or doc.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Document not found")
    return SuccessResponse(
        message="Document retrieved successfully",
        data=DocumentResponse(**doc.model_dump()).model_dump(),
    )


@router.patch("/{id}", response_model=SuccessResponse)
async def update_document(
    id: str,
    update_in: DocumentUpdate,
    current_user: UserInDB = Depends(get_current_user),
):
    update_data = update_in.model_dump(exclude_unset=True)
    updated = await document_repo.update(id, current_user.id, update_data)
    if not updated:
        raise HTTPException(status_code=404, detail="Document not found")
    return SuccessResponse(
        message="Document updated successfully",
        data=DocumentResponse(**updated.model_dump()).model_dump(),
    )


@router.post("/{id}/favorite", response_model=SuccessResponse)
async def toggle_favorite_document(id: str, current_user: UserInDB = Depends(get_current_user)):
    doc = await document_repo.get_by_id(id)
    if not doc or doc.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Document not found")
    updated = await document_repo.update(id, current_user.id, {"is_favorite": not doc.is_favorite})
    return SuccessResponse(
        message="Document favorite status updated",
        data=DocumentResponse(**updated.model_dump()).model_dump(),
    )


@router.get("/{id}/download")
async def download_document(id: str, current_user: UserInDB = Depends(get_current_user)):
    doc = await document_repo.get_by_id(id)
    if not doc or doc.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Document not found")
    if not doc.storage_path or not os.path.exists(doc.storage_path):
        raise HTTPException(status_code=404, detail="Document file missing on disk")
    return FileResponse(path=doc.storage_path, filename=doc.original_name)


@router.post("/{id}/replace", response_model=SuccessResponse)
@limiter.limit("20/minute")
async def replace_document(
    request: Request,
    id: str,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: UserInDB = Depends(get_current_user),
):
    doc = await document_repo.get_by_id(id)
    if not doc or doc.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Document not found")

    old_path = doc.storage_path
    upload_info = await upload_service.process_upload(file)
    await rag_service.delete_document_vectors_async(id, current_user.id)

    updated = await document_repo.update(
        id,
        current_user.id,
        {
            "file_name": upload_info["file_name"],
            "original_name": upload_info["original_name"],
            "file_type": upload_info["file_type"],
            "file_size": upload_info["file_size"],
            "sha256": upload_info.get("sha256"),
            "storage_path": upload_info["storage_path"],
            "processing_status": "Pending",
            "embedding_status": "Pending",
        },
    )
    if old_path and old_path != upload_info["storage_path"] and os.path.exists(old_path):
        try:
            os.remove(old_path)
        except OSError:
            pass

    background_tasks.add_task(
        background_process_document,
        upload_info["storage_path"],
        upload_info["file_type"],
        {
            "document_id": str(id),
            "user_id": str(current_user.id),
            "subject_id": doc.subject_id or "",
            "document_name": upload_info["original_name"],
        },
    )
    return SuccessResponse(
        message="Document replaced successfully",
        data=DocumentResponse(**updated.model_dump()).model_dump(),
    )


@router.delete("/{id}", response_model=SuccessResponse)
async def delete_document(id: str, current_user: UserInDB = Depends(get_current_user)):
    doc = await document_repo.get_by_id(id)
    if not doc or doc.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Document not found")

    if doc.storage_path and os.path.exists(doc.storage_path):
        try:
            os.remove(doc.storage_path)
        except OSError:
            pass

    await rag_service.delete_document_vectors_async(id, current_user.id)
    deleted = await document_repo.delete(id, current_user.id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
    return SuccessResponse(message="Document deleted successfully")
