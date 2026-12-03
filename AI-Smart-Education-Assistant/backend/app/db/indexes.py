import logging
from typing import Any, List

logger = logging.getLogger(__name__)


async def ensure_indexes(db: Any) -> List[str]:
    """Create MongoDB indexes for all collections idempotently at startup."""
    created: List[str] = []
    if db is None:
        return created

    index_specs = [
        ("users", [("email", 1)], {"unique": True, "name": "idx_users_email_unique"}),
        ("documents", [("user_id", 1), ("upload_date", -1)], {"name": "idx_documents_user_upload"}),
        ("documents", [("user_id", 1), ("sha256", 1)], {"name": "idx_documents_user_sha256"}),
        ("chats", [("user_id", 1), ("updated_at", -1)], {"name": "idx_chats_user_updated"}),
        ("chats", [("share_id", 1)], {"sparse": True, "name": "idx_chats_share_id"}),
        ("chat_messages", [("session_id", 1), ("created_at", 1)], {"name": "idx_chat_messages_session"}),
        ("quizzes", [("user_id", 1), ("created_at", -1)], {"name": "idx_quizzes_user_created"}),
        ("flashcards", [("user_id", 1), ("document_id", 1), ("next_review_date", 1)], {"name": "idx_flashcards_user_doc_review"}),
        ("flashcards", [("user_id", 1), ("deck_name", 1), ("created_date", -1)], {"name": "idx_flashcards_user_deck_created"}),
        ("flashcards", [("user_id", 1), ("last_reviewed", -1)], {"name": "idx_flashcards_user_last_reviewed"}),
        ("study_plans", [("user_id", 1), ("created_at", -1)], {"name": "idx_study_plans_user_created"}),
        ("notes", [("user_id", 1), ("updated_at", -1)], {"name": "idx_notes_user_updated"}),
        ("mindmaps", [("user_id", 1), ("updated_at", -1)], {"name": "idx_mindmaps_user_updated"}),
        ("mock_tests", [("user_id", 1), ("created_at", -1)], {"name": "idx_mock_tests_user_created"}),
        ("sessions", [("user_id", 1), ("last_seen", -1)], {"name": "idx_sessions_user_seen"}),
        ("refresh_tokens", [("user_id", 1), ("revoked", 1)], {"name": "idx_refresh_tokens_user_revoked"}),
        ("refresh_tokens", [("expires_at", 1)], {"expireAfterSeconds": 0, "name": "idx_refresh_tokens_ttl"}),
        ("revoked_tokens", [("revoked_at", 1)], {"expireAfterSeconds": 2592000, "name": "idx_revoked_tokens_ttl"}),
        ("subjects", [("user_id", 1), ("created_date", -1)], {"name": "idx_subjects_user_created"}),
        ("notifications", [("user_id", 1), ("created_at", -1)], {"name": "idx_notifications_user_created"}),
        ("activity_events", [("user_id", 1), ("local_date", -1)], {"name": "idx_activity_events_user_date"}),
    ]

    for col_name, keys, opts in index_specs:
        try:
            await db[col_name].create_index(keys, **opts)
            created.append(f"{col_name}:{opts['name']}")
        except Exception as exc:
            logger.warning(f"Index creation skipped for {col_name} ({opts.get('name')}): {exc}")
    return created
