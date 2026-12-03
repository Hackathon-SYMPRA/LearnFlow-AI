import asyncio
import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Dict, List, Optional
from app.core.config import settings

logger = logging.getLogger(__name__)

# In-memory dev outbox for test inspection ONLY (never returned to unauthenticated HTTP callers)
_dev_outbox: List[Dict[str, str]] = []


def get_dev_outbox() -> List[Dict[str, str]]:
    return list(_dev_outbox)


def clear_dev_outbox() -> None:
    _dev_outbox.clear()


def _resolve_from_address() -> str:
    configured = (settings.SMTP_FROM_EMAIL or "").strip()
    smtp_user = (settings.SMTP_USER or "").strip()
    if smtp_user and (not configured or configured == "noreply@learnflow.ai"):
        return smtp_user
    if smtp_user and "gmail.com" in (settings.SMTP_HOST or "").lower():
        # Gmail marks mismatched From domains as spoofed/Spam
        return smtp_user
    return configured or smtp_user or "noreply@learnflow.ai"


def _send_smtp_sync(to_email: str, subject: str, body: str, html_body: Optional[str] = None) -> bool:
    from_addr = _resolve_from_address()
    domain = from_addr.split("@", 1)[1] if "@" in from_addr else "learnflow.ai"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr(("LearnFlow AI", from_addr))
    msg["To"] = to_email
    msg["Reply-To"] = from_addr
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=domain)
    msg.set_content(body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
        if settings.SMTP_USE_TLS:
            server.starttls()
        if settings.SMTP_USER and settings.SMTP_PASSWORD:
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.send_message(msg)
    return True


async def send_email(to_email: str, subject: str, body: str, html_body: Optional[str] = None) -> bool:
    """Send email via configured SMTP or record in dev outbox without leaking tokens in HTTP responses."""
    if settings.SMTP_HOST:
        try:
            await asyncio.to_thread(_send_smtp_sync, to_email, subject, body, html_body)
            return True
        except Exception as exc:
            logger.error(f"SMTP delivery failed for {to_email}: {exc}")
            if settings.ENV != "development":
                return False

    # Development / offline fallback mailer (never returns tokens over HTTP)
    _dev_outbox.append({"to": to_email, "subject": subject, "body": body})
    if len(_dev_outbox) > 100:
        del _dev_outbox[0]
    logger.info(f"[DEV_MAILER] Queued '{subject}' for {to_email}")
    return True
