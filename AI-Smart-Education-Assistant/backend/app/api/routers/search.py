from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from app.api.deps import get_current_user
from app.models.document import DocumentResponse
from app.models.user import UserInDB
from app.schemas.response import SuccessResponse
from app.services.search import search_service

router = APIRouter()

@router.get("/", response_model=SuccessResponse)
async def global_search(
    keyword: Optional[str] = Query(None, min_length=1),
    query: Optional[str] = Query(None, min_length=1),
    current_user: UserInDB = Depends(get_current_user),
):
    term = (keyword or query or "").strip()
    if not term:
        raise HTTPException(status_code=422, detail="A non-empty keyword or query parameter is required")
    results = await search_service.global_search(current_user.id, term)
    serialized_results = {
        "documents": [DocumentResponse(**d.model_dump()).model_dump() for d in results.get("documents", [])],
        "chats": [c.model_dump() for c in results.get("chats", [])],
        "subjects": [s.model_dump() for s in results.get("subjects", [])],
    }
    return SuccessResponse(message="Search completed", data=serialized_results)
