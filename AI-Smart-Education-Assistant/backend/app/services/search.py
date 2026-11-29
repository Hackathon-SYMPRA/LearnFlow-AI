from typing import Dict, Any, List
from app.repositories.document import document_repo
from app.repositories.chat import chat_repo
from app.repositories.subject import subject_repo

class SearchService:
    async def global_search(self, user_id: str, keyword: str) -> Dict[str, List[Any]]:
        results = {"documents": [], "chats": [], "subjects": []}
        kw = (keyword or "").strip().lower()
        if not kw:
            return results
        
        docs = await document_repo.get_by_user(user_id, limit=500)
        results["documents"] = [
            d for d in docs
            if kw in (d.original_name or "").lower() or kw in (d.file_name or "").lower()
        ]
        
        chats = await chat_repo.get_by_user(user_id, limit=500)
        results["chats"] = [c for c in chats if kw in (c.title or "").lower()]
        
        subjects = await subject_repo.get_by_user(user_id, limit=500)
        results["subjects"] = [
            s for s in subjects
            if kw in (s.subject_name or "").lower() or kw in (s.subject_code or "").lower()
        ]
        
        return results

search_service = SearchService()
