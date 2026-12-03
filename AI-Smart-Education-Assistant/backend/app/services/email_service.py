import logging
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# In-memory dev outbox for test inspection ONLY (SMTP disabled per app auth configuration)
_dev_outbox: List[Dict[str, str]] = []


def get_dev_outbox() -> List[Dict[str, str]]:
    return list(_dev_outbox)


def clear_dev_outbox() -> None:
    _dev_outbox.clear()


async def send_email(to_email: str, subject: str, body: str, html_body: Optional[str] = None) -> bool:
    """SMTP delivery disabled; record message metadata in in-memory outbox without external SMTP calls."""
    _dev_outbox.append({"to": to_email, "subject": subject, "body": body})
    if len(_dev_outbox) > 100:
        del _dev_outbox[0]
    logger.info(f"[MAILER_DISABLED] Recorded '{subject}' for {to_email} (no external SMTP sent)")
    return True
