import unittest
from unittest.mock import patch
from datetime import datetime, timezone

from app.models.subject import SubjectBase, SubjectInDB
from app.models.document import DocumentInDB
from app.repositories.base import BaseRepository
from app.repositories.document import DocumentRepository
from app.services.analytics import analytics_service
from app.services.chat import chat_service
from app.services.flashcard import flashcard_service
from app.services.notification import notification_service
from app.services.quiz import quiz_service
from app.services.search import search_service
from app.services.settings import settings_service
from app.services.study_planner import study_planner_service
from app.services.subject import subject_service
from app.services.ai.agent_parser import _extract_first_json_object
from tests.conftest import FakeCollection


class TestServicesAndRepositories(unittest.IsolatedAsyncioTestCase):
    def test_all_domain_services_expose_crud_methods(self):
        services = [
            subject_service,
            analytics_service,
            chat_service,
            quiz_service,
            flashcard_service,
            study_planner_service,
        ]
        for svc in services:
            for method in ("create", "get_by_id", "get_by_user", "update", "delete"):
                self.assertTrue(hasattr(svc, method), f"{svc} missing {method}")

        for method in ("get_or_create", "update_for_user"):
            self.assertTrue(hasattr(settings_service, method), f"settings_service missing {method}")

        for method in ("create", "list_for_user", "mark_read", "mark_all_read", "delete", "clear_all", "unread_count"):
            self.assertTrue(hasattr(notification_service, method), f"notification_service missing {method}")

    async def test_base_repository_ownership_and_filter_sanitization(self):
        fake_col = FakeCollection(
            [
                {
                    "_id": "s1",
                    "user_id": "owner-1",
                    "subject_name": "Physics",
                    "color": "#3B82F6",
                    "icon": "Atom",
                    "document_count": 0,
                    "created_date": datetime.now(timezone.utc),
                },
                {
                    "_id": "s2",
                    "user_id": "owner-2",
                    "subject_name": "Chemistry",
                    "color": "#10B981",
                    "icon": "FlaskConical",
                    "document_count": 0,
                    "created_date": datetime.now(timezone.utc),
                },
            ]
        )
        repo = BaseRepository(SubjectInDB, "subjects")
        with patch.object(repo, "_get_collection", return_value=fake_col):
            # Attacker tries to inject user_id/id via filters
            res = await repo.get_by_user("owner-1", filters={"user_id": "owner-2", "_id": "s2"})
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0].id, "s1")

            # limit <= 0 must return []
            self.assertEqual(await repo.get_by_user("owner-1", limit=0), [])

            # Cross-user update must fail atomically
            denied_update = await repo.update("s2", {"subject_name": "Hacked"}, user_id="owner-1")
            self.assertIsNone(denied_update)

            # Owner update strips protected fields
            ok_update = await repo.update(
                "s1",
                {"_id": "evil", "user_id": "owner-2", "subject_name": "Quantum Physics"},
                user_id="owner-1",
            )
            self.assertIsNotNone(ok_update)
            self.assertEqual(ok_update.subject_name, "Quantum Physics")
            self.assertEqual(ok_update.user_id, "owner-1")

            # Cross-user delete must return False
            self.assertFalse(await repo.delete("s2", user_id="owner-1"))
            self.assertTrue(await repo.delete("s1", user_id="owner-1"))

            # Create uses model defaults and assigns user_id + timestamps
            created = await repo.create(SubjectBase(subject_name="Math"), user_id="owner-1")
            self.assertEqual(created.user_id, "owner-1")
            self.assertEqual(created.subject_name, "Math")
            self.assertIsNotNone(created.created_date)

    async def test_document_repository_idor_delete_guard(self):
        fake_col = FakeCollection(
            [
                {
                    "_id": "d1",
                    "user_id": "user-a",
                    "file_name": "secret.pdf",
                    "original_name": "Secret Notes.pdf",
                    "file_type": "application/pdf",
                    "file_size": 1024,
                    "storage_path": "/uploads/secret.pdf",
                    "upload_date": datetime.now(timezone.utc),
                    "processing_status": "Completed",
                    "ocr_status": "Completed",
                    "embedding_status": "Completed",
                }
            ]
        )
        doc_repo = DocumentRepository()
        with patch.object(doc_repo, "_get_collection", return_value=fake_col):
            # Another user cannot delete user-a's document
            deleted = await doc_repo.delete("d1", user_id="user-b")
            self.assertFalse(deleted)
            self.assertEqual(len(fake_col.docs), 1)

            # Owner can delete it
            deleted_owner = await doc_repo.delete("d1", user_id="user-a")
            self.assertTrue(deleted_owner)
            self.assertEqual(len(fake_col.docs), 0)

    def test_extract_first_json_object_handles_braces_in_strings(self):
        raw = 'Here is output:\n```json\n{"intent": "CHAT", "parameters": {"text": "brace } inside"}, "reply": "ok"}\n```\nExtra trailing {bad'
        extracted = _extract_first_json_object(raw)
        self.assertTrue(extracted.startswith('{"intent": "CHAT"'))
        self.assertTrue(extracted.endswith('"reply": "ok"}'))

    async def test_search_service_matches_original_name(self):
        from unittest.mock import AsyncMock

        sample_doc = DocumentInDB(
            _id="doc-1",
            user_id="user-1",
            file_name="uuid-stored-file.pdf",
            original_name="Thermodynamics Notes.pdf",
            file_type="application/pdf",
            file_size=512,
            storage_path="/uploads/uuid-stored-file.pdf",
            upload_date=datetime.now(timezone.utc),
            processing_status="Completed",
            ocr_status="Completed",
            embedding_status="Completed",
        )
        with (
            patch("app.services.search.document_repo.get_by_user", AsyncMock(return_value=[sample_doc])),
            patch("app.services.search.chat_repo.get_by_user", AsyncMock(return_value=[])),
            patch("app.services.search.subject_repo.get_by_user", AsyncMock(return_value=[])),
        ):
            results = await search_service.global_search("user-1", "thermodynamics")
            self.assertEqual(len(results["documents"]), 1)
            self.assertEqual(results["documents"][0].id, "doc-1")


if __name__ == "__main__":
    unittest.main()
