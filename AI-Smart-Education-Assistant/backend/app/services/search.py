from typing import Dict, Any, List
from app.repositories.document import document_repo
from app.repositories.chat import chat_repo
from app.repositories.subject import subject_repo
from app.services.ai.rag_service import rag_service


def _chat_matches_keyword(chat: Any, kw: str) -> bool:
    if kw in (getattr(chat, "title", "") or "").lower():
        return True
    if kw in (getattr(chat, "chat_type", "") or "").lower():
        return True
    for topic in getattr(chat, "topics", None) or []:
        if kw in str(topic).lower():
            return True
    for msg in getattr(chat, "messages", None) or []:
        if kw in str((msg or {}).get("content") or "").lower():
            return True
    return False


class SearchService:
    async def global_search(self, user_id: str, keyword: str) -> Dict[str, List[Any]]:
        results = {"documents": [], "chats": [], "subjects": []}
        kw = (keyword or "").strip().lower()
        if not kw:
            return results

        subjects = await subject_repo.get_by_user(user_id, limit=500)
        subject_name_by_id = {str(s.id): (s.subject_name or "") for s in subjects}
        results["subjects"] = [
            s
            for s in subjects
            if kw in (s.subject_name or "").lower()
            or kw in (s.subject_code or "").lower()
        ]

        docs = await document_repo.get_by_user(user_id, limit=500)
        matched_content_doc_ids: set[str] = set()
        try:
            chunks = await rag_service.similarity_search_async(kw, user_id, top_k=10)
            for ch in chunks or []:
                meta = ch.get("metadata") or {}
                did = meta.get("document_id")
                content = str(ch.get("content") or "").lower()
                if did and kw in content:
                    matched_content_doc_ids.add(str(did))
        except Exception:
            pass

        results["documents"] = [
            d
            for d in docs
            if kw in (d.original_name or "").lower()
            or kw in (d.file_name or "").lower()
            or kw in (d.subject_id or "").lower()
            or kw in subject_name_by_id.get(str(d.subject_id or ""), "").lower()
            or str(d.id) in matched_content_doc_ids
        ]

        chats = await chat_repo.get_by_user(user_id, limit=500)
        results["chats"] = [c for c in chats if _chat_matches_keyword(c, kw)]

        return results


search_service = SearchService()
