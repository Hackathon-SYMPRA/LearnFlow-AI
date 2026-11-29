"""Shared in-memory test doubles for backend unittest suites."""
from typing import Any, Dict, List, Optional


class FakeCursor:
    def __init__(self, docs: List[Dict[str, Any]]):
        self._docs = list(docs)

    def skip(self, count: int) -> "FakeCursor":
        self._docs = self._docs[max(0, count) :]
        return self

    def limit(self, count: int) -> "FakeCursor":
        if count > 0:
            self._docs = self._docs[:count]
        return self

    def sort(self, sort_spec) -> "FakeCursor":
        return self

    async def to_list(self, length: int = 100) -> List[Dict[str, Any]]:
        return [dict(d) for d in self._docs[:length]]


class FakeCollection:
    def __init__(self, initial: Optional[List[Dict[str, Any]]] = None):
        self.docs: List[Dict[str, Any]] = [dict(d) for d in (initial or [])]
        self.last_query: Optional[Dict[str, Any]] = None

    @staticmethod
    def _matches(doc: Dict[str, Any], query: Dict[str, Any]) -> bool:
        for k, v in query.items():
            if doc.get(k) != v:
                return False
        return True

    async def find_one(self, query: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        self.last_query = dict(query)
        for doc in self.docs:
            if self._matches(doc, query):
                return dict(doc)
        return None

    def find(self, query: Dict[str, Any]) -> FakeCursor:
        self.last_query = dict(query)
        matched = [d for d in self.docs if self._matches(d, query)]
        return FakeCursor(matched)

    async def insert_one(self, doc: Dict[str, Any]):
        self.docs.append(dict(doc))
        return type("InsertResult", (), {"inserted_id": doc.get("_id")})()

    async def update_one(self, query: Dict[str, Any], update: Dict[str, Any]):
        self.last_query = dict(query)
        for doc in self.docs:
            if self._matches(doc, query):
                if "$set" in update:
                    doc.update(update["$set"])
                return type("UpdateResult", (), {"matched_count": 1, "modified_count": 1})()
        return type("UpdateResult", (), {"matched_count": 0, "modified_count": 0})()

    async def delete_one(self, query: Dict[str, Any]):
        self.last_query = dict(query)
        for idx, doc in enumerate(self.docs):
            if self._matches(doc, query):
                self.docs.pop(idx)
                return type("DeleteResult", (), {"deleted_count": 1})()
        return type("DeleteResult", (), {"deleted_count": 0})()

    async def delete_many(self, query: Dict[str, Any]):
        self.last_query = dict(query)
        before = len(self.docs)
        self.docs = [d for d in self.docs if not self._matches(d, query)]
        return type("DeleteResult", (), {"deleted_count": before - len(self.docs)})()
