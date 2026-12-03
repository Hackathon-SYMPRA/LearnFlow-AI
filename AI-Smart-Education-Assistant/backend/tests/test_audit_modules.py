import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.main import app
from app.models.subject import SubjectInDB
from app.repositories.base import BaseRepository
from app.services.activity_service import compute_streaks
from tests.conftest import FakeCollection, FakeCursor


class PatchedFakeCursor(FakeCursor):
    def sort(self, sort_spec, direction=None):
        if isinstance(sort_spec, str):
            sort_spec = [(sort_spec, direction if direction is not None else 1)]
        return super().sort(sort_spec)


class PatchedFakeCollection(FakeCollection):
    @classmethod
    def _match(cls, doc, query):
        for k, v in (query or {}).items():
            if k == "$or":
                if not any(cls._match(doc, sub) for sub in v):
                    return False
            elif isinstance(v, dict) and "$regex" in v:
                import re
                flags = re.IGNORECASE if "i" in v.get("$options", "") else 0
                if not re.search(v["$regex"], str(doc.get(k, "") or ""), flags):
                    return False
            elif isinstance(v, dict) and "$in" in v:
                if doc.get(k) not in v["$in"]:
                    return False
            else:
                if doc.get(k) != v:
                    return False
        return True

    async def find_one(self, query=None):
        self.last_query = dict(query or {})
        for d in self.docs:
            if self._match(d, query):
                return dict(d)
        return None

    def find(self, query=None):
        self.last_query = dict(query or {})
        return PatchedFakeCursor([dict(d) for d in self.docs if self._match(d, query)])

    async def update_many(self, query, update_doc):
        modified = 0
        sets = (update_doc or {}).get("$set", {})
        for d in self.docs:
            if self._match(d, query):
                d.update(sets)
                modified += 1
        return MagicMock(modified_count=modified)

    async def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not self._match(d, query)]
        return MagicMock(deleted_count=before - len(self.docs))


def make_fake_db():
    cols = {
        k: PatchedFakeCollection()
        for k in [
            "users", "documents", "chats", "chat_messages", "quizzes",
            "flashcards", "study_plans", "subjects", "analytics",
            "notifications", "settings", "revoked_tokens", "refresh_tokens",
            "sessions", "notes", "mindmaps", "mock_tests", "activity_events",
            "oauth_states",
        ]
    }
    fake_db = MagicMock()
    fake_db.__getitem__.side_effect = lambda name: cols.setdefault(name, PatchedFakeCollection())
    return fake_db, cols


class TestModule02DashboardAndAnalytics(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    async def test_g2_empty_update_idor_returns_none(self):
        fake_col = PatchedFakeCollection(
            [{
                "_id": "sub-owner-1",
                "user_id": "owner-1",
                "subject_name": "Math",
                "color": "#3B82F6",
                "icon": "BookOpen",
                "document_count": 0,
                "created_date": datetime.now(timezone.utc),
            }]
        )
        repo = BaseRepository(SubjectInDB, "subjects")
        with patch.object(repo, "_get_collection", return_value=fake_col):
            res = await repo.update("sub-owner-1", {}, user_id="attacker-2")
            self.assertIsNone(res)

    def test_m02_analytics_forge_blocked_streaks_and_ai_health(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        cols["users"].docs.append({
            "_id": "u-a",
            "email": "a@example.com",
            "full_name": "Alice",
            "hashed_password": "x",
            "role": "Student",
            "status": "Active",
            "is_verified": True,
            "token_version": 1,
            "created_at": now,
            "updated_at": now,
        })
        tok = create_access_token("u-a", token_version=1)
        headers = {"Authorization": f"Bearer {tok}"}

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
        ):
            # Forged POST /analytics/ rejected (403)
            forged = self.client.post(
                "/api/v1/analytics/",
                headers=headers,
                json={"total_study_hours": 999.0, "learning_streak": 365},
            )
            self.assertEqual(forged.status_code, 403)

            # Bounded study session accepted cleanly
            sess = self.client.post(
                "/api/v1/analytics/study-session",
                headers=headers,
                json={"duration_minutes": 30, "subject": "Math", "idempotency_key": "k1"},
            )
            self.assertEqual(sess.status_code, 201)

            ov = self.client.get("/api/v1/analytics/overview", headers=headers)
            self.assertEqual(ov.status_code, 200)
            data = ov.json()["data"]
            self.assertEqual(data["total_study_hours"], 0.5)
            self.assertEqual(data["learning_streak"], 1)
            self.assertIn("daily_series", data)
            self.assertIn("last_activity", data)
            self.assertIn("level_progress_pct", data)

            ai_h = self.client.get("/api/v1/health/ai")
            self.assertEqual(ai_h.status_code, 200)
            self.assertIn("isReady", ai_h.json()["data"])

    def test_streak_calculation_timezones_and_missed_days(self):
        today = datetime.now(timezone.utc).date()
        dates_ok = {
            (today - timedelta(days=2)).strftime("%Y-%m-%d"),
            (today - timedelta(days=1)).strftime("%Y-%m-%d"),
            today.strftime("%Y-%m-%d"),
        }
        s1 = compute_streaks(dates_ok, tz_offset_minutes=0)
        self.assertEqual(s1["current_streak"], 3)
        self.assertEqual(s1["longest_streak"], 3)

        dates_broken = {
            (today - timedelta(days=5)).strftime("%Y-%m-%d"),
            (today - timedelta(days=4)).strftime("%Y-%m-%d"),
        }
        s2 = compute_streaks(dates_broken, tz_offset_minutes=0)
        self.assertEqual(s2["current_streak"], 0)
        self.assertEqual(s2["longest_streak"], 2)


class TestModule03UploadCenter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_m03_upload_formats_magic_bytes_dedup_quota_and_idor(self):
        import io
        import os
        import tempfile
        from PIL import Image
        from app.services.ai.document_processor import document_processor

        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        for uid, em in (("u-a", "a@ex.com"), ("u-b", "b@ex.com")):
            cols["users"].docs.append({
                "_id": uid,
                "email": em,
                "full_name": uid,
                "hashed_password": "x",
                "role": "Student",
                "status": "Active",
                "is_verified": True,
                "token_version": 1,
                "default_subject": "Physics",
                "created_at": now,
                "updated_at": now,
            })
        ha = {"Authorization": f"Bearer {create_access_token('u-a')}"}
        hb = {"Authorization": f"Bearer {create_access_token('u-b')}"}

        def _img_bytes(fmt):
            buf = io.BytesIO()
            Image.new("RGB", (8, 8), color="blue").save(buf, format=fmt)
            return buf.getvalue()

        with tempfile.TemporaryDirectory() as td:
            with (
                patch("app.db.mongodb.get_database", return_value=fake_db),
                patch("app.repositories.user.get_database", return_value=fake_db),
                patch("app.repositories.document.get_database", return_value=fake_db),
                patch("app.services.auth.get_database", return_value=fake_db),
                patch("app.services.upload.UPLOAD_DIRECTORY", td),
                patch("app.api.routers.upload.background_process_document", AsyncMock()),
                patch("app.services.ai.rag_service.rag_service.delete_document_vectors_async", AsyncMock()),
            ):
                # 0-byte rejected (400)
                r_zero = self.client.post("/api/v1/documents/", headers=ha, files={"file": ("empty.txt", b"", "text/plain")})
                self.assertEqual(r_zero.status_code, 400)

                # Spoofed PDF rejected (400)
                r_spoof = self.client.post("/api/v1/documents/", headers=ha, files={"file": ("fake.pdf", b"%PDF-1.4 fake", "application/pdf")})
                self.assertEqual(r_spoof.status_code, 400)

                # Spoofed DOCX rejected (400)
                r_docx_spoof = self.client.post("/api/v1/documents/", headers=ha, files={"file": ("evil.docx", b"not-a-zip", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
                self.assertEqual(r_docx_spoof.status_code, 400)

                # Valid .md, .webp, .gif accepted (200) + .md extraction works
                r_md = self.client.post("/api/v1/documents/", headers=ha, files={"file": ("notes.md", b"# Heading\nNewton second law F=ma", "text/markdown")})
                self.assertEqual(r_md.status_code, 200)
                self.assertEqual(r_md.json()["data"]["subject_id"], "Physics")
                doc_id = r_md.json()["data"]["id"]

                md_path = os.path.join(td, r_md.json()["data"]["file_name"])
                self.assertIn("Newton second law", document_processor.extract_text(md_path, "md"))

                r_webp = self.client.post("/api/v1/documents/", headers=ha, files={"file": ("diag.webp", _img_bytes("WEBP"), "image/webp")})
                self.assertEqual(r_webp.status_code, 200)

                r_gif = self.client.post("/api/v1/documents/", headers=ha, files={"file": ("anim.gif", _img_bytes("GIF"), "image/gif")})
                self.assertEqual(r_gif.status_code, 200)

                # Duplicate SHA-256 upload deduplicates
                r_dup = self.client.post("/api/v1/documents/", headers=ha, files={"file": ("notes_copy.md", b"# Heading\nNewton second law F=ma", "text/markdown")})
                self.assertEqual(r_dup.status_code, 200)
                self.assertTrue(r_dup.json()["data"]["duplicate"])
                self.assertEqual(r_dup.json()["data"]["id"], doc_id)

                # Cross-user IDOR denied (404)
                self.assertEqual(self.client.get(f"/api/v1/documents/{doc_id}", headers=hb).status_code, 404)
                self.assertEqual(self.client.get(f"/api/v1/documents/{doc_id}/download", headers=hb).status_code, 404)
                self.assertEqual(self.client.delete(f"/api/v1/documents/{doc_id}", headers=hb).status_code, 404)

                # Quota exceeded (5 GB) -> 413
                cols["documents"].docs[0]["file_size"] = 5 * 1024 * 1024 * 1024
                r_quota = self.client.post("/api/v1/documents/", headers=ha, files={"file": ("more.txt", b"hello world", "text/plain")})
                self.assertEqual(r_quota.status_code, 413)


class TestModule04AIChat(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_m04_ai_chat_citations_topics_regenerate_share_search_and_security(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        for uid, em in (("u-chat-a", "chata@ex.com"), ("u-chat-b", "chatb@ex.com")):
            cols["users"].docs.append({
                "_id": uid,
                "email": em,
                "full_name": uid,
                "hashed_password": "x",
                "role": "Student",
                "status": "Active",
                "is_verified": True,
                "token_version": 1,
                "created_at": now,
                "updated_at": now,
            })
        ha = {"Authorization": f"Bearer {create_access_token('u-chat-a')}"}
        hb = {"Authorization": f"Bearer {create_access_token('u-chat-b')}"}

        doc_id = "doc-chat-001"
        cols["documents"].docs.append({
            "_id": doc_id,
            "user_id": "u-chat-a",
            "original_name": "Neural_Networks_Guide.pdf",
            "file_name": "nn.pdf",
            "storage_path": "/tmp/nn.pdf",
            "file_size": 2048,
            "file_type": "pdf",
            "status": "Completed",
            "created_at": now,
            "updated_at": now,
        })

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
            patch("app.api.routers.chats.rag_service.similarity_search_async", new=AsyncMock(return_value=[
                {"content": "Backpropagation computes gradients via chain rule.", "score": 0.12, "metadata": {"document_id": doc_id, "document_name": "Neural_Networks_Guide.pdf", "chunk_number": 2}}
            ])),
            patch("app.api.routers.chats.ai_generator.generate_chat_response", new=AsyncMock(side_effect=[
                "Gradient descent optimizes weights using backpropagation.",
                "Regenerated answer explaining gradient descent cleanly.",
            ])),
            patch("app.api.routers.chats.ai_generator.extract_response_topics", new=AsyncMock(return_value=["Backpropagation", "Gradient Descent"])),
        ):
            r_create = self.client.post(
                "/api/v1/chat/sessions/",
                headers=ha,
                json={"title": "AI Study Chat", "documentIds": [doc_id]},
            )
            self.assertEqual(r_create.status_code, 201)
            cid = r_create.json()["data"]["id"]

            # Whitespace & >4000 char validation -> 422
            self.assertEqual(
                self.client.post(f"/api/v1/chat/sessions/{cid}/messages", headers=ha, json={"message": "   "}).status_code,
                422,
            )
            self.assertEqual(
                self.client.post(f"/api/v1/chat/sessions/{cid}/messages", headers=ha, json={"message": "x" * 4005}).status_code,
                422,
            )

            # Send message with XSS tag + idempotency key -> structured citations + topics + sanitized storage
            r_msg = self.client.post(
                f"/api/v1/chat/sessions/{cid}/messages",
                headers=ha,
                json={"message": "<script>alert(1)</script>Explain backprop", "idempotency_key": "idem-1"},
            )
            self.assertEqual(r_msg.status_code, 200)
            mdata = r_msg.json()["data"]
            self.assertTrue(mdata["grounded"])
            self.assertEqual(len(mdata["citations"]), 1)
            self.assertEqual(mdata["citations"][0]["documentName"], "Neural_Networks_Guide.pdf")
            self.assertEqual(mdata["topics"], ["Backpropagation", "Gradient Descent"])
            self.assertNotIn("<script>", mdata["user_message"]["content"].lower())
            self.assertEqual(len(cols["chat_messages"].docs), 2)

            # Duplicate idempotency_key -> deduplicated, still 2 messages
            r_dup = self.client.post(
                f"/api/v1/chat/sessions/{cid}/messages",
                headers=ha,
                json={"message": "Explain backprop", "idempotency_key": "idem-1"},
            )
            self.assertEqual(r_dup.status_code, 200)
            self.assertTrue(r_dup.json()["data"].get("deduplicated"))
            self.assertEqual(len(cols["chats"].docs[0]["messages"]), 2)

            # Regenerate -> replaces assistant turn WITHOUT duplicating user message
            r_regen = self.client.post(f"/api/v1/chat/sessions/{cid}/regenerate", headers=ha, json={})
            self.assertEqual(r_regen.status_code, 200)
            self.assertIn("Regenerated answer", r_regen.json()["data"]["response"])
            msgs_after_regen = cols["chats"].docs[0]["messages"]
            self.assertEqual(len(msgs_after_regen), 2)
            self.assertEqual(len([m for m in msgs_after_regen if m["role"] == "user"]), 1)

            # Failed stream mid-generation MUST NOT persist orphaned user turn
            async def _failing_stream(*args, **kwargs):
                if False:
                    yield ""
                raise RuntimeError("Upstream stream dropped")

            with patch("app.api.routers.chats.ai_generator.generate_chat_stream", new=_failing_stream):
                r_fail_stream = self.client.post(
                    f"/api/v1/chat/sessions/{cid}/messages/stream",
                    headers=ha,
                    json={"message": "Should not orphan"},
                )
                self.assertEqual(r_fail_stream.status_code, 200)
                self.assertEqual(len(cols["chats"].docs[0]["messages"]), 2)

            # Successful stream persists user + assistant atomically
            async def _ok_stream(*args, **kwargs):
                yield "Streamed "
                yield "ReLU summary."

            with patch("app.api.routers.chats.ai_generator.generate_chat_stream", new=_ok_stream):
                r_ok_stream = self.client.post(
                    f"/api/v1/chat/sessions/{cid}/messages/stream",
                    headers=ha,
                    json={"message": "Explain ReLU activation"},
                )
                self.assertEqual(r_ok_stream.status_code, 200)
                self.assertIn("Streamed ReLU summary.", r_ok_stream.text)
                self.assertEqual(len(cols["chats"].docs[0]["messages"]), 4)

            # Search across message content (not just title) & pagination
            r_search = self.client.get("/api/v1/chat/sessions/?q=gradient", headers=ha)
            self.assertEqual(r_search.status_code, 200)
            self.assertEqual(len(r_search.json()["data"]), 1)

            r_global = self.client.get("/api/v1/search/?keyword=ReLU", headers=ha)
            self.assertEqual(r_global.status_code, 200)
            self.assertEqual(len(r_global.json()["data"]["chats"]), 1)

            r_pag = self.client.get(f"/api/v1/chat/sessions/{cid}/messages?skip=1&limit=2", headers=ha)
            self.assertEqual(r_pag.status_code, 200)
            self.assertEqual(r_pag.json()["data"]["total"], 4)
            self.assertEqual(len(r_pag.json()["data"]["items"]), 2)

            # Private by default -> share link works publicly -> revoke returns 404
            self.assertEqual(self.client.get(f"/api/v1/chat/sessions/{cid}", headers=hb).status_code, 404)
            self.assertEqual(self.client.post(f"/api/v1/chat/sessions/{cid}/share", headers=hb).status_code, 404)

            r_share = self.client.post(f"/api/v1/chat/sessions/{cid}/share", headers=ha)
            self.assertEqual(r_share.status_code, 200)
            share_id = r_share.json()["data"]["share_id"]

            r_pub = self.client.get(f"/api/v1/chat/sessions/shared/{share_id}")
            self.assertEqual(r_pub.status_code, 200)
            self.assertEqual(r_pub.json()["data"]["title"], "AI Study Chat")
            self.assertNotIn("user_id", r_pub.json()["data"])

            r_rev = self.client.delete(f"/api/v1/chat/sessions/{cid}/share", headers=ha)
            self.assertEqual(r_rev.status_code, 200)
            self.assertEqual(self.client.get(f"/api/v1/chat/sessions/shared/{share_id}").status_code, 404)


class TestModule05NotesGenerator(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_m05_notes_crud_validation_completed_only_pdf_export_and_idor(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        for uid, em in (("u-note-a", "notea@ex.com"), ("u-note-b", "noteb@ex.com")):
            cols["users"].docs.append({
                "_id": uid,
                "email": em,
                "full_name": uid,
                "hashed_password": "x",
                "role": "Student",
                "status": "Active",
                "is_verified": True,
                "token_version": 1,
                "created_at": now,
                "updated_at": now,
            })
        ha = {"Authorization": f"Bearer {create_access_token('u-note-a')}"}
        hb = {"Authorization": f"Bearer {create_access_token('u-note-b')}"}

        cols["documents"].docs.extend([
            {
                "_id": "doc-pending",
                "user_id": "u-note-a",
                "original_name": "Pending.pdf",
                "file_name": "p.pdf",
                "storage_path": "/tmp/p.pdf",
                "file_size": 100,
                "file_type": "pdf",
                "processing_status": "Processing",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": "doc-ready-nochunks",
                "user_id": "u-note-a",
                "original_name": "Blank_File.pdf",
                "file_name": "blank.pdf",
                "storage_path": "/tmp/nonexistent_blank.pdf",
                "file_size": 100,
                "file_type": "pdf",
                "processing_status": "Completed",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": "doc-ready-ok",
                "user_id": "u-note-a",
                "original_name": "Thermodynamics.md",
                "file_name": "thermo.md",
                "storage_path": "/tmp/thermo.md",
                "file_size": 500,
                "file_type": "md",
                "processing_status": "Completed",
                "created_at": now,
                "updated_at": now,
            },
        ])

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
            patch("app.api.routers.ai.rag_service.similarity_search_async", new=AsyncMock(side_effect=[
                [],
                [{"content": "First law of thermodynamics conserves energy.", "score": 0.1, "metadata": {"document_id": "doc-ready-ok"}}],
            ])),
            patch("app.api.routers.ai.ai_generator.generate_notes", new=AsyncMock(return_value="# Thermodynamics Notes\n- Energy is conserved.")),
            patch("app.api.routers.ai.ai_generator.generate_notes_for_topic", new=AsyncMock(return_value="# Relativity\nE = mc^2")),
        ):
            # Pending doc rejected (400) & Completed doc with zero chunks/text rejects silent filename fallback (400)
            self.assertEqual(
                self.client.post("/api/v1/ai/generate/notes", headers=ha, json={"document_id": "doc-pending"}).status_code,
                400,
            )
            self.assertEqual(
                self.client.post("/api/v1/ai/generate/notes", headers=ha, json={"document_id": "doc-ready-nochunks"}).status_code,
                400,
            )

            # Empty/1-char & >300 topic validation -> 422
            self.assertEqual(
                self.client.post("/api/v1/ai/generate/notes", headers=ha, json={"topic": "a"}).status_code,
                422,
            )
            self.assertEqual(
                self.client.post("/api/v1/ai/generate/notes", headers=ha, json={"topic": "x" * 305}).status_code,
                422,
            )

            # Valid Completed doc generation auto-saves note + logs idempotency + awards analytics XP
            r_doc = self.client.post(
                "/api/v1/ai/generate/notes",
                headers=ha,
                json={"document_id": "doc-ready-ok", "subject": "Physics", "academic_level": "Undergraduate", "language": "Hindi", "idempotency_key": "note-idem-1"},
            )
            self.assertEqual(r_doc.status_code, 200)
            note_obj = r_doc.json()["data"]["note"]
            note_id = note_obj["id"]
            self.assertEqual(note_obj["subject"], "Physics")
            self.assertEqual(note_obj["language"], "Hindi")
            self.assertEqual(len(cols["notes"].docs), 1)

            # Duplicate idempotency key does NOT create duplicate MongoDB note
            r_dup = self.client.post(
                "/api/v1/ai/generate/notes",
                headers=ha,
                json={"topic": "Relativity", "idempotency_key": "note-idem-1"},
            )
            self.assertEqual(r_dup.status_code, 200)
            self.assertTrue(r_dup.json()["data"].get("deduplicated"))
            self.assertEqual(len(cols["notes"].docs), 1)

            # Topic generation with subject/level
            r_topic = self.client.post(
                "/api/v1/ai/generate/notes/topic",
                headers=ha,
                json={"topic": "Special Relativity", "subject": "Physics"},
            )
            self.assertEqual(r_topic.status_code, 200)
            self.assertEqual(len(cols["notes"].docs), 2)

            # List paginated, edit with version check, export PDF & MD, delete, and IDOR 404
            r_list = self.client.get("/api/v1/notes/?limit=1&skip=0", headers=ha)
            self.assertEqual(r_list.status_code, 200)
            self.assertEqual(r_list.json()["data"]["total"], 2)
            self.assertEqual(len(r_list.json()["data"]["items"]), 1)

            r_patch = self.client.patch(f"/api/v1/notes/{note_id}", headers=ha, json={"title": "Edited Thermo", "content": "# Updated content", "expected_version": 1})
            self.assertEqual(r_patch.status_code, 200)
            self.assertEqual(r_patch.json()["data"]["version"], 2)
            self.assertEqual(self.client.patch(f"/api/v1/notes/{note_id}", headers=ha, json={"title": "Stale", "expected_version": 1}).status_code, 409)

            r_pdf = self.client.get(f"/api/v1/notes/{note_id}/export?format=pdf", headers=ha)
            self.assertEqual(r_pdf.status_code, 200)
            self.assertTrue(r_pdf.content.startswith(b"%PDF-1.4"))
            r_md = self.client.get(f"/api/v1/notes/{note_id}/export?format=md", headers=ha)
            self.assertEqual(r_md.status_code, 200)
            self.assertIn("Updated content", r_md.text)

            # IDOR checks
            self.assertEqual(self.client.get(f"/api/v1/notes/{note_id}", headers=hb).status_code, 404)
            self.assertEqual(self.client.patch(f"/api/v1/notes/{note_id}", headers=hb, json={"title": "Hijacked"}).status_code, 404)
            self.assertEqual(self.client.delete(f"/api/v1/notes/{note_id}", headers=hb).status_code, 404)

            # Owner delete + analytics count check
            self.assertEqual(self.client.delete(f"/api/v1/notes/{note_id}", headers=ha).status_code, 200)
            r_ov = self.client.get("/api/v1/analytics/overview", headers=ha)
            self.assertEqual(r_ov.status_code, 200)
            self.assertEqual(r_ov.json()["data"]["total_notes"], 1)


class TestModule06MindMap(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_m06_mindmap_dedup_layout_crud_export_note_source_and_idor(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        for uid, em in (("u-mm-a", "mma@ex.com"), ("u-mm-b", "mmb@ex.com")):
            cols["users"].docs.append({
                "_id": uid,
                "email": em,
                "full_name": uid,
                "hashed_password": "x",
                "role": "Student",
                "status": "Active",
                "is_verified": True,
                "token_version": 1,
                "created_at": now,
                "updated_at": now,
            })
        ha = {"Authorization": f"Bearer {create_access_token('u-mm-a')}"}
        hb = {"Authorization": f"Bearer {create_access_token('u-mm-b')}"}

        cols["documents"].docs.extend([
            {
                "_id": "mm-doc-pending",
                "user_id": "u-mm-a",
                "original_name": "PendingOS.pdf",
                "file_name": "p.pdf",
                "storage_path": "/tmp/p.pdf",
                "file_size": 100,
                "file_type": "pdf",
                "processing_status": "Pending",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": "mm-doc-ok",
                "user_id": "u-mm-a",
                "original_name": "OperatingSystems.pdf",
                "file_name": "os.pdf",
                "storage_path": "/tmp/os.pdf",
                "file_size": 500,
                "file_type": "pdf",
                "processing_status": "Completed",
                "created_at": now,
                "updated_at": now,
            },
        ])
        cols["notes"].docs.append({
            "_id": "mm-note-1",
            "user_id": "u-mm-a",
            "title": "OS Scheduling Notes",
            "content": "# Scheduling\nFCFS, SJF, Round Robin.",
            "subject": "OS",
            "language": "English",
            "note_type": "Summary",
            "version": 1,
            "created_at": now,
            "updated_at": now,
        })

        sample_graph_with_dups_and_orphan = json.dumps({
            "nodes": [
                {"id": "1", "data": {"label": "Operating Systems", "description": "Root"}},
                {"id": "2", "data": {"label": "CPU Scheduling"}},
                {"id": "3", "data": {"label": "cpu scheduling", "description": "Duplicate node to merge"}},
                {"id": "4", "data": {"label": "Memory Paging"}},
            ],
            "edges": [
                {"id": "e1", "source": "1", "target": "2"},
                {"id": "e2", "source": "1", "target": "3"},
                {"id": "e3", "source": "99", "target": "2"},
            ],
        })
        sample_note_graph = json.dumps({
            "nodes": [
                {"id": "n1", "data": {"label": "CPU Scheduling"}},
                {"id": "n2", "data": {"label": "Round Robin"}},
            ],
            "edges": [{"id": "e1", "source": "n1", "target": "n2"}],
        })

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
            patch("app.api.routers.ai.rag_service.similarity_search_async", new=AsyncMock(return_value=[
                {"content": "Operating systems manage CPU scheduling and memory paging.", "score": 0.1, "metadata": {"document_id": "mm-doc-ok"}}
            ])),
            patch("app.api.routers.ai.ai_generator.generate_mindmap", new=AsyncMock(side_effect=[
                sample_graph_with_dups_and_orphan,
                sample_note_graph,
                "{malformed json",
            ])),
        ):
            self.assertEqual(
                self.client.post("/api/v1/ai/generate/mindmap", headers=ha, json={"document_id": "mm-doc-pending"}).status_code,
                400,
            )

            # Doc mind map deduplicates ("cpu scheduling"), repairs orphan ("Memory Paging"), assigns non-overlapping coords, and persists
            r_mm = self.client.post(
                "/api/v1/ai/generate/mindmap",
                headers=ha,
                json={"document_id": "mm-doc-ok", "idempotency_key": "mm-k1"},
            )
            self.assertEqual(r_mm.status_code, 200)
            mm_data = r_mm.json()["data"]["mindmap"]
            saved_mm = r_mm.json()["data"]["saved_mindmap"]
            mm_id = saved_mm["id"]

            labels = [n["data"]["label"].lower() for n in mm_data["nodes"]]
            self.assertEqual(labels.count("cpu scheduling"), 1)
            self.assertEqual(len(mm_data["nodes"]), 3)
            # Orphan node #4 connected cleanly to root "1" and no dangling source "99"
            edge_pairs = {(e["source"], e["target"]) for e in mm_data["edges"]}
            self.assertIn(("1", "4"), edge_pairs)
            self.assertNotIn(("99", "2"), edge_pairs)
            # Non-overlapping positions at same level
            level1_xs = [n["position"]["x"] for n in mm_data["nodes"] if n["position"]["y"] > 0]
            self.assertEqual(len(level1_xs), len(set(level1_xs)))

            # Idempotency deduplicates
            r_dup = self.client.post(
                "/api/v1/ai/generate/mindmap",
                headers=ha,
                json={"document_id": "mm-doc-ok", "idempotency_key": "mm-k1"},
            )
            self.assertEqual(r_dup.status_code, 200)
            self.assertTrue(r_dup.json()["data"].get("deduplicated"))
            self.assertEqual(len(cols["mindmaps"].docs), 1)

            # Generate from saved Note
            r_from_note = self.client.post("/api/v1/ai/generate/mindmap", headers=ha, json={"note_id": "mm-note-1"})
            self.assertEqual(r_from_note.status_code, 200)
            self.assertEqual(len(cols["mindmaps"].docs), 2)

            # Malformed AI JSON -> 502 cleanly
            self.assertEqual(
                self.client.post("/api/v1/ai/generate/mindmap", headers=ha, json={"document_id": "mm-doc-ok"}).status_code,
                502,
            )

            # CRUD + SVG/PDF exports + IDOR (404) + analytics XP/count
            r_rename = self.client.patch(f"/api/v1/mindmaps/{mm_id}", headers=ha, json={"title": "OS Architecture Map"})
            self.assertEqual(r_rename.status_code, 200)
            self.assertEqual(r_rename.json()["data"]["title"], "OS Architecture Map")

            r_svg = self.client.get(f"/api/v1/mindmaps/{mm_id}/export?format=svg", headers=ha)
            self.assertEqual(r_svg.status_code, 200)
            self.assertIn("<svg", r_svg.text)

            r_pdf = self.client.get(f"/api/v1/mindmaps/{mm_id}/export?format=pdf", headers=ha)
            self.assertEqual(r_pdf.status_code, 200)
            self.assertTrue(r_pdf.content.startswith(b"%PDF-1.4"))

            self.assertEqual(self.client.get(f"/api/v1/mindmaps/{mm_id}", headers=hb).status_code, 404)
            self.assertEqual(self.client.delete(f"/api/v1/mindmaps/{mm_id}", headers=hb).status_code, 404)

            self.assertEqual(self.client.delete(f"/api/v1/mindmaps/{mm_id}", headers=ha).status_code, 200)
            r_ov = self.client.get("/api/v1/analytics/overview", headers=ha)
            self.assertEqual(r_ov.status_code, 200)
            self.assertEqual(r_ov.json()["data"]["total_mindmaps"], 1)


class TestModule07AITeacher(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_m07_mock_test_lifecycle_rubric_dedup_strict_doc_and_idor(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        for uid, em in (("u-mt-a", "mta@ex.com"), ("u-mt-b", "mtb@ex.com")):
            cols["users"].docs.append({
                "_id": uid,
                "email": em,
                "full_name": uid,
                "hashed_password": "x",
                "role": "Student",
                "status": "Active",
                "is_verified": True,
                "token_version": 1,
                "created_at": now,
                "updated_at": now,
            })
        ha = {"Authorization": f"Bearer {create_access_token('u-mt-a')}"}
        hb = {"Authorization": f"Bearer {create_access_token('u-mt-b')}"}

        cols["documents"].docs.extend([
            {
                "_id": "mt-doc-pending",
                "user_id": "u-mt-a",
                "original_name": "PendingDoc.pdf",
                "file_name": "pd.pdf",
                "storage_path": "/tmp/pd.pdf",
                "file_size": 100,
                "file_type": "pdf",
                "processing_status": "Pending",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": "mt-doc-ok",
                "user_id": "u-mt-a",
                "original_name": "Networking_Notes.txt",
                "file_name": "net.txt",
                "storage_path": "/tmp/net.txt",
                "file_size": 400,
                "file_type": "txt",
                "processing_status": "Completed",
                "created_at": now,
                "updated_at": now,
            },
        ])

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
            patch("app.services.ai.rag_service.rag_service.similarity_search_async", new=AsyncMock(return_value=[
                {"content": "TCP uses three-way handshake SYN, SYN-ACK, ACK.", "score": 0.1, "metadata": {"document_id": "mt-doc-ok"}}
            ])),
            patch("app.api.routers.mock_tests.ai_generator.generate_mock_test_question", new=AsyncMock(side_effect=[
                "Explain the TCP three-way handshake.",
                "How does UDP differ from TCP in reliability?",
            ])),
            patch("app.api.routers.mock_tests.ai_generator.evaluate_mock_test_structured", new=AsyncMock(side_effect=[
                {
                    "score": 9.0,
                    "max_score": 10.0,
                    "verdict": "Correct",
                    "topic": "TCP Handshake",
                    "rubric_notes": "Accurate explanation of SYN/SYN-ACK/ACK.",
                    "missing_points": [],
                    "model_answer": "SYN, SYN-ACK, ACK.",
                    "improvement_tip": "",
                    "next_difficulty": "Hard",
                },
                {
                    "score": 3.0,
                    "max_score": 10.0,
                    "verdict": "Incorrect",
                    "topic": "UDP Reliability",
                    "rubric_notes": "Missed connectionless best-effort delivery.",
                    "missing_points": ["Connectionless", "No retransmission"],
                    "model_answer": "UDP is connectionless without ACKs.",
                    "improvement_tip": "Review transport layer comparison.",
                    "next_difficulty": "Medium",
                },
            ])),
        ):
            # Strict doc check rejects Pending doc (400) & missing doc (404) + legacy route blocks silent fallback (404/400)
            self.assertEqual(
                self.client.post("/api/v1/mock-tests/", headers=ha, json={"document_id": "mt-doc-pending"}).status_code,
                400,
            )
            self.assertEqual(
                self.client.post("/api/v1/mock-tests/", headers=ha, json={"document_id": "nonexistent-id"}).status_code,
                404,
            )
            with patch("app.services.ai.rag_service.rag_service.similarity_search_async", new=AsyncMock(return_value=[])):
                self.assertEqual(
                    self.client.post("/api/v1/ai/mock-test/question", headers=ha, json={"document_id": "mt-doc-ok"}).status_code,
                    400,
                )
            self.assertEqual(
                self.client.post("/api/v1/ai/mock-test/question", headers=hb, json={"document_id": "mt-doc-ok"}).status_code,
                404,
            )

            # Start persistent mock test with max_questions=2, Hindi/English, adaptive difficulty
            r_start = self.client.post(
                "/api/v1/mock-tests/",
                headers=ha,
                json={"document_id": "mt-doc-ok", "language": "Hindi", "difficulty": "Medium", "adaptive_difficulty": True, "max_questions": 2},
            )
            self.assertEqual(r_start.status_code, 201)
            mt_obj = r_start.json()["data"]
            mt_id = mt_obj["id"]
            self.assertEqual(mt_obj["status"], "Active")
            self.assertEqual(mt_obj["language"], "Hindi")
            self.assertEqual(mt_obj["asked_questions"], ["Explain the TCP three-way handshake."])

            # Empty/whitespace answer rejected -> 422
            self.assertEqual(
                self.client.post(f"/api/v1/mock-tests/{mt_id}/answer", headers=ha, json={"user_answer": "   "}).status_code,
                422,
            )

            # Submit Q1 answer with idempotency key -> rubric score saved, adaptive difficulty jumps to Hard
            r_a1 = self.client.post(
                f"/api/v1/mock-tests/{mt_id}/answer",
                headers=ha,
                json={"user_answer": "Client sends SYN, server replies SYN-ACK, client sends ACK.", "idempotency_key": "mt-k1"},
            )
            self.assertEqual(r_a1.status_code, 200)
            self.assertFalse(r_a1.json()["data"]["completed"])
            self.assertEqual(r_a1.json()["data"]["session"]["difficulty"], "Hard")
            self.assertEqual(len(r_a1.json()["data"]["session"]["asked_questions"]), 2)

            # Duplicate submit with same idempotency_key -> deduplicated
            r_dup = self.client.post(
                f"/api/v1/mock-tests/{mt_id}/answer",
                headers=ha,
                json={"user_answer": "Duplicate attempt", "idempotency_key": "mt-k1"},
            )
            self.assertEqual(r_dup.status_code, 200)
            self.assertTrue(r_dup.json()["data"].get("deduplicated"))
            self.assertEqual(len(cols["mock_tests"].docs[0]["items"]), 1)

            # Submit Q2 -> completes exam, computes backend percentage (12/20 = 60.0%), strong & weak topics
            r_a2 = self.client.post(
                f"/api/v1/mock-tests/{mt_id}/answer",
                headers=ha,
                json={"user_answer": "UDP is fast.", "idempotency_key": "mt-k2"},
            )
            self.assertEqual(r_a2.status_code, 200)
            self.assertTrue(r_a2.json()["data"]["completed"])
            sess_done = r_a2.json()["data"]["session"]
            self.assertEqual(sess_done["status"], "Completed")
            self.assertEqual(sess_done["percentage"], 60.0)
            self.assertEqual(sess_done["performance_level"], "Good")
            self.assertIn("TCP Handshake", sess_done["strong_topics"])
            self.assertIn("UDP Reliability", sess_done["weak_topics"])

            # IDOR check & analytics count/XP
            self.assertEqual(self.client.get(f"/api/v1/mock-tests/{mt_id}", headers=hb).status_code, 404)
            self.assertEqual(self.client.delete(f"/api/v1/mock-tests/{mt_id}", headers=hb).status_code, 404)

            r_ov = self.client.get("/api/v1/analytics/overview", headers=ha)
            self.assertEqual(r_ov.status_code, 200)
            self.assertEqual(r_ov.json()["data"]["total_mock_tests"], 1)


class TestModule08QuizGenerator(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_m08_quiz_types_hidden_answers_server_grading_timer_and_anti_tamper(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        for uid, em in (("u-qz-a", "qza@ex.com"), ("u-qz-b", "qzb@ex.com")):
            cols["users"].docs.append({
                "_id": uid,
                "email": em,
                "full_name": uid,
                "hashed_password": "x",
                "role": "Student",
                "status": "Active",
                "is_verified": True,
                "token_version": 1,
                "created_at": now,
                "updated_at": now,
            })
        ha = {"Authorization": f"Bearer {create_access_token('u-qz-a')}"}
        hb = {"Authorization": f"Bearer {create_access_token('u-qz-b')}"}

        cols["documents"].docs.append({
            "_id": "qz-doc-pending",
            "user_id": "u-qz-a",
            "original_name": "Pending.pdf",
            "file_name": "p.pdf",
            "storage_path": "/tmp/p.pdf",
            "file_size": 100,
            "file_type": "pdf",
            "processing_status": "Pending",
            "created_at": now,
            "updated_at": now,
        })

        mixed_quiz = json.dumps([
            {"id": "q1", "question_type": "MCQ", "question": "What does HTTP stand for?", "options": ["HyperText Transfer Protocol", "High Text", "Hyperlink Tool", "None"], "answer": "HyperText Transfer Protocol", "explanation": "HTTP stands for HyperText Transfer Protocol.", "topic": "Web Basics"},
            {"id": "q2", "question_type": "True/False", "question": "TLS runs over transport layer.", "options": ["True", "False"], "answer": "True", "explanation": "TLS secures TCP.", "topic": "Security"},
            {"id": "q3", "question_type": "Fill Blanks", "question": "Port 443 is used for ____.", "options": [], "answer": "HTTPS", "accepted_answers": ["HTTPS", "TLS"], "explanation": "HTTPS defaults to 443.", "topic": "Web Basics"},
            {"id": "q4", "question_type": "Short Answer", "question": "Define DNS.", "options": [], "answer": "Translates domain names to IP addresses.", "explanation": "Domain Name System.", "topic": "Networking"},
        ])

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
            patch("app.api.routers.quizzes.ai_generator.generate_quiz", new=AsyncMock(return_value=mixed_quiz)),
            patch("app.api.routers.quizzes.ai_generator.evaluate_short_answer", new=AsyncMock(return_value={"is_correct": True, "score_fraction": 1.0, "feedback": "Accurate definition."})),
        ):
            # Pending doc rejected (400), empty request rejected (422)
            self.assertEqual(self.client.post("/api/v1/quizzes/generate", headers=ha, json={"documentIds": ["qz-doc-pending"]}).status_code, 400)
            self.assertEqual(self.client.post("/api/v1/quizzes/generate", headers=ha, json={"documentIds": []}).status_code, 422)

            # Topic-only multi-type exam mode quiz generation succeeds without documents (200)
            r_gen = self.client.post(
                "/api/v1/quizzes/generate",
                headers=ha,
                json={
                    "topic": "Web Networking",
                    "subject": "Computer Networks",
                    "difficulty": "Medium",
                    "num_questions": 4,
                    "questionTypes": ["mcq", "true-false", "fill-blanks", "short-answer"],
                    "exam_mode": True,
                    "exam_duration": 10,
                    "idempotency_key": "qz-idem-1",
                },
            )
            self.assertEqual(r_gen.status_code, 200)
            gdata = r_gen.json()["data"]
            quiz_id = gdata["quiz_id"]
            self.assertEqual(len(gdata["questions"]), 4)
            # Answer keys & explanations MUST NOT be exposed before submission!
            for q in gdata["questions"]:
                self.assertNotIn("answer", q)
                self.assertNotIn("correctAnswer", q)
                self.assertNotIn("explanation", q)
            self.assertGreater(gdata["remaining_seconds"], 0)

            # Duplicate generate with same idempotency_key deduplicates
            r_dup = self.client.post(
                "/api/v1/quizzes/generate",
                headers=ha,
                json={"topic": "Web Networking", "idempotency_key": "qz-idem-1"},
            )
            self.assertEqual(r_dup.status_code, 200)
            self.assertTrue(r_dup.json()["data"].get("deduplicated"))
            self.assertEqual(len(cols["quizzes"].docs), 1)

            # Score tampering MUST BE REJECTED (400 / 422)
            self.assertEqual(
                self.client.post(f"/api/v1/quizzes/{quiz_id}/attempts", headers=ha, json={"answers": {}, "score": 999, "percentage": 99}).status_code,
                400,
            )
            self.assertEqual(
                self.client.post(f"/api/v1/quizzes/{quiz_id}/attempts", headers=ha, json={"answers": {}, "score": 100, "percentage": 999}).status_code,
                422,
            )

            # Draft saves cleanly & persists across GET
            self.assertEqual(self.client.patch(f"/api/v1/quizzes/{quiz_id}/draft", headers=ha, json={"draft_answers": {"q1": 0}}).status_code, 200)
            self.assertEqual(self.client.get(f"/api/v1/quizzes/{quiz_id}", headers=hb).status_code, 404)

            # Real submission grades MCQ, True/False (false->wrong), Fill Blanks (case-insensitive), and AI Short Answer cleanly
            r_sub = self.client.post(
                f"/api/v1/quizzes/{quiz_id}/attempts",
                headers=ha,
                json={
                    "answers": {"q1": 0, "q2": False, "q3": "https", "q4": "Maps domain names to IP addresses"},
                    "idempotency_key": "att-1",
                },
            )
            self.assertEqual(r_sub.status_code, 200)
            sub_data = r_sub.json()["data"]
            self.assertEqual(sub_data["correct_count"], 3)
            self.assertEqual(sub_data["percentage"], 75.0)
            self.assertTrue(any(w["topic"] == "Security" for w in sub_data["weak_topics"]))
            # Now answers are revealed for review!
            self.assertIn("answer", sub_data["questions"][0])


class TestModule09M10Flashcards(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_m09_m10_sm2_dedup_strict_doc_anti_tamper_decks_export_and_idor(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        for uid, em in (("u-fc-a", "fca@ex.com"), ("u-fc-b", "fcb@ex.com")):
            cols["users"].docs.append({
                "_id": uid,
                "email": em,
                "full_name": uid,
                "hashed_password": "x",
                "role": "Student",
                "status": "Active",
                "is_verified": True,
                "token_version": 1,
                "created_at": now,
                "updated_at": now,
            })
        ha = {"Authorization": f"Bearer {create_access_token('u-fc-a')}"}
        hb = {"Authorization": f"Bearer {create_access_token('u-fc-b')}"}

        cols["documents"].docs.extend([
            {
                "_id": "fc-doc-pending",
                "user_id": "u-fc-a",
                "original_name": "Pending.pdf",
                "file_name": "p.pdf",
                "storage_path": "/tmp/p.pdf",
                "file_size": 100,
                "file_type": "pdf",
                "processing_status": "Pending",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": "fc-doc-ok1",
                "user_id": "u-fc-a",
                "original_name": "Physics_Ch1.pdf",
                "file_name": "ph1.pdf",
                "storage_path": "/tmp/ph1.pdf",
                "file_size": 500,
                "file_type": "pdf",
                "processing_status": "Completed",
                "created_at": now,
                "updated_at": now,
            },
        ])

        good_batch = json.dumps({
            "flashcards": [
                {"question": "What is Newton's Second Law?", "answer": "F = ma", "difficulty": "Medium", "topic": "Dynamics"},
                {"question": "What is Newton's Second Law?", "answer": "Duplicate inside batch", "difficulty": "Medium"},
                {"question": "=SUM(A1:A2) Unit of Force?", "answer": "Newton (kg*m/s^2)", "difficulty": "Easy", "topic": "Units"},
            ]
        })

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
            patch("app.services.ai.rag_service.rag_service.similarity_search_async", new=AsyncMock(return_value=[
                {"content": "Force equals mass times acceleration (F = ma).", "score": 0.1, "metadata": {"document_id": "fc-doc-ok1"}}
            ])),
            patch("app.api.routers.flashcards.ai_generator.generate_flashcards", new=AsyncMock(side_effect=[
                "not valid json at all",
                good_batch,
                good_batch,
                json.dumps({"flashcards": [{"question": "State Newton's Third Law", "answer": "Equal and opposite reaction"}]}),
            ])),
        ):
            # Strict validation checks
            self.assertEqual(self.client.post("/api/v1/flashcards/generate", headers=ha, json={"documentIds": ["fc-doc-pending"]}).status_code, 400)
            self.assertEqual(self.client.post("/api/v1/flashcards/generate", headers=ha, json={}).status_code, 400)

            # Malformed AI JSON -> 502 cleanly
            self.assertEqual(self.client.post("/api/v1/flashcards/generate", headers=ha, json={"documentIds": ["fc-doc-ok1"]}).status_code, 502)

            # Valid generation deduplicates intra-batch duplicate -> creates 2 cards
            r_gen = self.client.post(
                "/api/v1/flashcards/generate",
                headers=ha,
                json={
                    "documentIds": ["fc-doc-ok1"],
                    "deck_name": "Mechanics Deck",
                    "difficulty": "Hard",
                    "language": "English",
                    "num_flashcards": 3,
                    "idempotency_key": "fc-idem-1",
                },
            )
            self.assertEqual(r_gen.status_code, 200)
            gdata = r_gen.json()["data"]
            self.assertEqual(len(gdata["flashcards"]), 2)
            self.assertEqual(gdata["skipped_duplicates"], 1)
            c1_id = gdata["flashcards"][0]["id"]
            c2_id = gdata["flashcards"][1]["id"]

            # Regenerating without idempotency key deduplicates against DB -> 0 new dupes!
            r_retry = self.client.post(
                "/api/v1/flashcards/generate",
                headers=ha,
                json={"documentIds": ["fc-doc-ok1"], "deck_name": "Mechanics Deck"},
            )
            self.assertEqual(r_retry.status_code, 200)
            self.assertEqual(len(r_retry.json()["data"]["flashcards"]), 0)
            self.assertGreaterEqual(r_retry.json()["data"]["skipped_duplicates"], 2)

            # Anti-tamper check: sending review_count or mastery_state is rejected (422)
            self.assertEqual(
                self.client.post(f"/api/v1/flashcards/{c1_id}/review", headers=ha, json={"quality": 5, "mastery_state": "mastered"}).status_code,
                422,
            )
            self.assertEqual(
                self.client.put(f"/api/v1/flashcards/{c1_id}", headers=ha, json={"review_count": 999}).status_code,
                422,
            )

            # SM-2 progression: Again -> difficult (0d), Good x3 -> mastered (interval > 6)
            r_again = self.client.post(f"/api/v1/flashcards/{c1_id}/review", headers=ha, json={"rating": "Again"})
            self.assertEqual(r_again.status_code, 200)
            self.assertEqual(r_again.json()["data"]["mastery_state"], "difficult")
            self.assertEqual(r_again.json()["data"]["interval_days"], 0)
            self.assertTrue(r_again.json()["data"]["is_due"])

            for expected_int in (1, 6):
                r_g = self.client.post(f"/api/v1/flashcards/{c2_id}/review", headers=ha, json={"quality": 4})
                self.assertEqual(r_g.status_code, 200)
                self.assertEqual(r_g.json()["data"]["interval_days"], expected_int)
            r_g3 = self.client.post(f"/api/v1/flashcards/{c2_id}/review", headers=ha, json={"rating": "Easy"})
            self.assertEqual(r_g3.status_code, 200)
            self.assertEqual(r_g3.json()["data"]["mastery_state"], "mastered")
            self.assertGreater(r_g3.json()["data"]["interval_days"], 6)
            self.assertFalse(r_g3.json()["data"]["is_due"])

            # Due-only filter + Analytics due_flashcards / mastered_flashcards parity
            r_due = self.client.get("/api/v1/flashcards/?due_only=true", headers=ha)
            self.assertEqual(r_due.status_code, 200)
            self.assertEqual(len(r_due.json()["data"]), 1)

            r_ov = self.client.get("/api/v1/analytics/overview", headers=ha)
            self.assertEqual(r_ov.status_code, 200)
            self.assertEqual(r_ov.json()["data"]["due_flashcards"], 1)
            self.assertEqual(r_ov.json()["data"]["mastered_flashcards"], 1)

            # Single-card regenerate + CSV formula-injection neutralization + IDOR 404
            r_reg = self.client.post(f"/api/v1/flashcards/{c1_id}/regenerate", headers=ha)
            self.assertEqual(r_reg.status_code, 200)
            self.assertIn("Third Law", r_reg.json()["data"]["question"])

            r_csv = self.client.get("/api/v1/flashcards/export?format=csv", headers=ha)
            self.assertEqual(r_csv.status_code, 200)
            self.assertIn("'=SUM(A1:A2)", r_csv.text)

            self.assertEqual(self.client.get(f"/api/v1/flashcards/{c1_id}", headers=hb).status_code, 404)
            self.assertEqual(self.client.delete(f"/api/v1/flashcards/{c1_id}", headers=hb).status_code, 404)

            # Rename & delete deck
            self.assertEqual(
                self.client.patch("/api/v1/flashcards/decks/rename", headers=ha, json={"old_name": "Mechanics Deck", "new_name": "Newtonian Physics"}).status_code,
                200,
            )
            self.assertEqual(self.client.delete("/api/v1/flashcards/decks/Newtonian%20Physics", headers=ha).status_code, 200)
            self.assertEqual(len(self.client.get("/api/v1/flashcards/", headers=ha).json()["data"]), 0)


class TestModule11StudyPlanner(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_m11_validation_overlap_timezone_ai_save_analytics_and_reminders(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        today_iso = now.date().isoformat()
        future_iso = (now.date() + timedelta(days=3)).isoformat()
        past_iso = (now.date() - timedelta(days=5)).isoformat()

        for uid, em in (("u-sp-a", "spa@ex.com"), ("u-sp-b", "spb@ex.com")):
            cols["users"].docs.append({
                "_id": uid,
                "email": em,
                "full_name": uid,
                "hashed_password": "x",
                "role": "Student",
                "status": "Active",
                "is_verified": True,
                "daily_study_goal": 4.5,
                "token_version": 1,
                "created_at": now,
                "updated_at": now,
            })
        ha = {"Authorization": f"Bearer {create_access_token('u-sp-a')}"}
        hb = {"Authorization": f"Bearer {create_access_token('u-sp-b')}"}

        ai_plan_json = json.dumps({
            "summary": "7-day Physics sprint",
            "tasks": [
                {"title": "AI Thermodynamics", "description": "Laws 1-2", "subject": "Physics", "day_offset": 0, "start_time": "09:30", "duration_minutes": 60, "priority": "High"},
                {"title": "AI Electromagnetism", "description": "Maxwell eqs", "subject": "Physics", "day_offset": 0, "start_time": "09:30", "duration_minutes": 60, "priority": "Medium"},
            ],
        })

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
            patch("app.api.routers.study_plans.ai_generator.generate_study_plan", new=AsyncMock(return_value=ai_plan_json)),
        ):
            # Past exam_date & past task date & end_time <= start_time rejected (422)
            self.assertEqual(
                self.client.post("/api/v1/study-plans/", headers=ha, json={"exam_date": past_iso, "daily_hours": 2}).status_code,
                422,
            )
            self.assertEqual(
                self.client.post("/api/v1/study-plans/", headers=ha, json={"exam_date": future_iso, "daily_hours": 2, "study_schedule": [{"title": "Old", "date": past_iso}]}).status_code,
                422,
            )
            self.assertEqual(
                self.client.post("/api/v1/study-plans/", headers=ha, json={"exam_date": future_iso, "daily_hours": 2, "study_schedule": [{"title": "Bad time", "date": today_iso, "start_time": "12:00", "end_time": "11:00"}]}).status_code,
                422,
            )

            # Overlapping active tasks rejected (409)
            r_ovl = self.client.post(
                "/api/v1/study-plans/",
                headers=ha,
                json={
                    "exam_date": future_iso,
                    "daily_hours": 4,
                    "study_schedule": [
                        {"id": "t1", "title": "Math", "date": today_iso, "start_time": "09:00", "end_time": "10:30"},
                        {"id": "t2", "title": "Chemistry", "date": today_iso, "start_time": "10:00", "end_time": "11:00"},
                    ],
                },
            )
            self.assertEqual(r_ovl.status_code, 409)

            # Idempotent valid plan creation + completion sync to Analytics
            plan_payload = {
                "exam_date": future_iso,
                "daily_hours": 4.5,
                "tz_offset_minutes": -330,
                "idempotency_key": "sp-idem-1",
                "study_schedule": [
                    {"id": "t1", "title": "Linear Algebra", "description": "Eigenvalues", "subject": "Math", "date": today_iso, "deadline": future_iso, "start_time": "09:00", "end_time": "10:30", "priority": "High"},
                    {"id": "t2", "title": "Organic Reactions", "subject": "Chemistry", "date": today_iso, "start_time": "11:00", "end_time": "12:00", "priority": "Medium"},
                ],
            }
            r_c1 = self.client.post("/api/v1/study-plans/", headers=ha, json=plan_payload)
            self.assertEqual(r_c1.status_code, 201)
            pid = r_c1.json()["data"]["id"]
            self.assertEqual(len(r_c1.json()["data"]["study_schedule"]), 2)
            self.assertEqual(r_c1.json()["data"]["study_schedule"][0]["duration_minutes"], 90)
            self.assertIn("T", r_c1.json()["data"]["study_schedule"][0]["scheduled_at"])

            # Repeated idempotent submit returns same plan without duplicating
            self.client.post("/api/v1/study-plans/", headers=ha, json=plan_payload)
            self.assertEqual(len(cols["study_plans"].docs), 1)

            # Empty PUT rejected (400), cross-user IDOR blocked (404)
            self.assertEqual(self.client.put(f"/api/v1/study-plans/{pid}", headers=ha, json={}).status_code, 400)
            self.assertEqual(self.client.get(f"/api/v1/study-plans/{pid}", headers=hb).status_code, 404)

            # Complete first task (90 min = 1.5h) -> progress=50% and Analytics total_study_hours=1.5
            t1_done = dict(r_c1.json()["data"]["study_schedule"][0], completed=True, status="completed")
            r_u = self.client.put(
                f"/api/v1/study-plans/{pid}",
                headers=ha,
                json={"study_schedule": [t1_done, r_c1.json()["data"]["study_schedule"][1]]},
            )
            self.assertEqual(r_u.status_code, 200)
            self.assertEqual(r_u.json()["data"]["progress"], 50)

            r_an = self.client.get("/api/v1/analytics/overview", headers=ha)
            self.assertEqual(r_an.status_code, 200)
            self.assertEqual(r_an.json()["data"]["completed_tasks"], 1)
            self.assertEqual(r_an.json()["data"]["total_study_hours"], 1.5)

            # AI Plan uses user daily_study_goal (4.5h), shifts overlapping slots & saves cleanly
            r_ai = self.client.post(
                "/api/v1/study-plans/generate",
                headers=ha,
                json={"topics": "Physics", "days": 3, "save": True},
            )
            self.assertEqual(r_ai.status_code, 200)
            gen_data = r_ai.json()["data"]
            self.assertEqual(gen_data["daily_hours_used"], 4.5)
            self.assertEqual(len(gen_data["tasks"]), 2)
            # Second AI task had conflicting 09:30 slot vs 1st AI task -> auto-shifted cleanly!
            self.assertNotEqual(gen_data["tasks"][0]["start_time"], gen_data["tasks"][1]["start_time"])
            self.assertIsNotNone(gen_data["saved_plan"])

            # Reminder sync creates deduplicated notifications for pending tasks due today
            r_rem1 = self.client.post("/api/v1/study-plans/reminders/sync", headers=ha, json={"tz_offset_minutes": 0})
            self.assertEqual(r_rem1.status_code, 200)
            self.assertGreaterEqual(r_rem1.json()["data"]["created"], 1)
            r_rem2 = self.client.post("/api/v1/study-plans/reminders/sync", headers=ha, json={"tz_offset_minutes": 0})
            self.assertEqual(r_rem2.json()["data"]["created"], 0)


class TestModule12M13HistoryAndAnalytics(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_m12_m13_history_search_pagination_and_analytics_parity(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        cols["users"].docs.append({
            "_id": "u-m12",
            "email": "m12@ex.com",
            "full_name": "M12 User",
            "hashed_password": "x",
            "role": "Student",
            "status": "Active",
            "is_verified": True,
            "token_version": 1,
            "created_at": now,
            "updated_at": now,
        })
        ha = {"Authorization": f"Bearer {create_access_token('u-m12')}"}

        # Chat session with older historical message containing keyword 'eigenvalue'
        cols["chats"].docs.append({
            "_id": "ch-hist-1",
            "user_id": "u-m12",
            "title": "Linear Algebra Session",
            "chat_type": "General",
            "messages": [
                {"role": "user", "content": "Explain eigenvalue decomposition in detail."},
                {"role": "assistant", "content": "Sure, A*v = lambda*v."},
                {"role": "user", "content": "Thanks!"},
            ],
            "created_at": now,
            "updated_at": now,
        })
        # One Completed doc & one Pending doc + one Quiz + one Subject without quiz
        cols["documents"].docs.extend([
            {"_id": "d-comp", "user_id": "u-m12", "original_name": "Done.pdf", "file_name": "d.pdf", "storage_path": "/tmp/d.pdf", "file_size": 100, "file_type": "pdf", "processing_status": "Completed", "created_at": now, "updated_at": now},
            {"_id": "d-pend", "user_id": "u-m12", "original_name": "Wait.pdf", "file_name": "w.pdf", "storage_path": "/tmp/w.pdf", "file_size": 100, "file_type": "pdf", "processing_status": "Pending", "created_at": now, "updated_at": now},
        ])
        cols["subjects"].docs.append({
            "_id": "sub-1",
            "user_id": "u-m12",
            "subject_name": "Physics",
            "document_count": 3,
            "created_date": now,
        })

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
        ):
            # Chat history full-message search finds older turn keyword
            r_q = self.client.get("/api/v1/chat/sessions/?q=eigenvalue&skip=0&limit=10", headers=ha)
            self.assertEqual(r_q.status_code, 200)
            self.assertEqual(len(r_q.json()["data"]), 1)

            # Analytics overview excludes Pending doc, reports 0% mastery when no quiz data (no doc_count*15 inflation)
            r_ov = self.client.get("/api/v1/analytics/overview?days=30", headers=ha)
            self.assertEqual(r_ov.status_code, 200)
            ov = r_ov.json()["data"]
            self.assertEqual(ov["total_documents"], 1)
            self.assertEqual(ov["uploaded_documents"], 2)
            self.assertEqual(ov["subject_stats"][0]["mastery_score"], 0.0)
            self.assertFalse(ov["subject_stats"][0]["has_quiz_data"])


class TestModule14To16Integration(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_m14_m15_m16_profile_email_change_2fa_sessions_export_and_cascade_delete(self):
        fake_db, cols = make_fake_db()
        now = datetime.now(timezone.utc)
        from app.core.security import _totp_at, get_password_hash
        from app.services.email_service import clear_dev_outbox, get_dev_outbox
        import re
        import time
        import urllib.parse

        clear_dev_outbox()
        for uid, em in (("u-14a", "u14a@ex.com"), ("u-14b", "taken@ex.com")):
            cols["users"].docs.append({
                "_id": uid,
                "email": em,
                "full_name": uid,
                "hashed_password": get_password_hash("StrongPass1!"),
                "role": "Student",
                "status": "Active",
                "is_verified": True,
                "token_version": 1,
                "daily_study_goal": 4.0,
                "created_at": now,
                "updated_at": now,
            })

        tok_a = create_access_token("u-14a", token_version=1, session_id="sess-1")
        ha = {"Authorization": f"Bearer {tok_a}"}
        cols["sessions"].docs.append({
            "_id": "sess-1",
            "user_id": "u-14a",
            "user_agent": "TestBrowser/1.0",
            "ip_address": "127.0.0.1",
            "created_at": now,
            "last_seen": now,
            "revoked": False,
        })
        cols["chats"].docs.append({"_id": "c-14", "user_id": "u-14a", "title": "Exportable Chat", "messages": [], "created_at": now, "updated_at": now})
        cols["notes"].docs.append({"_id": "n-14", "user_id": "u-14a", "title": "Exportable Note", "content": "Note body", "created_at": now, "updated_at": now})

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.api.routers.users.get_database", return_value=fake_db),
            patch("app.api.routers.analytics.get_database", return_value=fake_db),
            patch("app.services.activity_service.get_database", return_value=fake_db),
            patch("app.repositories.base.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.repositories.document.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
        ):
            # 1. Profile blocks unauthorized email/role tampering (422)
            self.assertEqual(
                self.client.patch("/api/v1/users/profile", headers=ha, json={"email": "hack@ex.com"}).status_code,
                422,
            )
            self.assertEqual(
                self.client.patch("/api/v1/users/profile", headers=ha, json={"role": "Admin"}).status_code,
                422,
            )

            # 2. Email-change enforces current password, uniqueness, and verification flow
            self.assertEqual(
                self.client.post("/api/v1/users/email-change", headers=ha, json={"new_email": "taken@ex.com", "current_password": "StrongPass1!"}).status_code,
                400,
            )
            r_ec = self.client.post(
                "/api/v1/users/email-change",
                headers=ha,
                json={"new_email": "u14a-new@ex.com", "current_password": "StrongPass1!"},
            )
            self.assertEqual(r_ec.status_code, 200)
            m = re.search(r"token=([^\s&]+)", get_dev_outbox()[-1]["body"])
            self.assertIsNotNone(m)
            v_tok = urllib.parse.unquote(m.group(1))
            self.assertEqual(self.client.post("/api/v1/auth/verify-email", json={"token": v_tok}).status_code, 200)
            self.assertEqual(cols["users"].docs[0]["email"], "u14a-new@ex.com")

            # 3. Settings Enum validation rejects invalid voice_speed (422) & syncs daily goal to user profile
            self.assertEqual(
                self.client.patch("/api/v1/settings/", headers=ha, json={"voice_speed": "WarpSpeed"}).status_code,
                422,
            )
            self.assertEqual(
                self.client.patch("/api/v1/settings/", headers=ha, json={"daily_study_goal": "6 hours", "language": "Hindi"}).status_code,
                200,
            )
            self.assertEqual(cols["users"].docs[0]["daily_study_goal"], 6.0)

            # 4. TOTP 2FA setup -> enable -> backup codes -> disable
            r_2s = self.client.post("/api/v1/users/2fa/setup", headers=ha)
            self.assertEqual(r_2s.status_code, 200)
            secret = r_2s.json()["data"]["secret"]
            totp_code = _totp_at(secret, int(time.time() // 30))
            r_2e = self.client.post("/api/v1/users/2fa/enable", headers=ha, json={"code": totp_code})
            self.assertEqual(r_2e.status_code, 200)
            self.assertEqual(len(r_2e.json()["data"]["backup_codes"]), 8)

            # 5. Active sessions list shows current session
            r_sess = self.client.get("/api/v1/users/sessions", headers=ha)
            self.assertEqual(r_sess.status_code, 200)
            self.assertTrue(any(s["id"] == "sess-1" and s["is_current"] for s in r_sess.json()["data"]))

            # 6. Complete GDPR Export contains chats, notes, user, settings without secret hashes
            r_exp = self.client.get("/api/v1/users/me/export", headers=ha)
            self.assertEqual(r_exp.status_code, 200)
            exp_data = r_exp.json()
            self.assertEqual(len(exp_data["chats"]), 1)
            self.assertEqual(len(exp_data["notes"]), 1)
            self.assertNotIn("hashed_password", exp_data["user"])

            # 7. Delete account requires password & cascade-deletes all data + invalidates token
            self.assertEqual(self.client.delete("/api/v1/users/me", headers=ha).status_code, 400)
            r_del = self.client.request("DELETE", "/api/v1/users/me", headers=ha, json={"current_password": "StrongPass1!"})
            self.assertEqual(r_del.status_code, 200)
            self.assertEqual(len(cols["chats"].docs), 0)
            self.assertEqual(len(cols["notes"].docs), 0)
            self.assertEqual(self.client.get("/api/v1/users/me", headers=ha).status_code, 401)


if __name__ == "__main__":
    unittest.main()
