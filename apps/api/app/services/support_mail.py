from __future__ import annotations

import logging
import smtplib
from datetime import datetime, timezone
from email.headerregistry import Address
from email.message import EmailMessage
from functools import lru_cache
from typing import Any, Protocol, Sequence

from app.core.config import Settings, get_settings
from app.db.support_requests import AttachmentRow, CommentRow, RequestRow

logger = logging.getLogger(__name__)

SEPARATOR = "-" * 40

HELP_TYPE_LABELS: dict[str, str] = {
    "question": "I have a question",
    "bug": "I want to report a bug",
    "feature": "I want to request a feature",
}


def _clean_header(val: str | None) -> str:
    if not val:
        return ""
    return " ".join(val.split())


def format_when(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%b %d, %Y, %I:%M %p UTC")


def request_link(base_url: str, request_id: int) -> str:
    return f"{base_url.rstrip('/')}/community/requests/{request_id}"


def attachment_link(base_url: str, request_id: int, attachment_id: int) -> str:
    return f"{base_url.rstrip('/')}/api/v1/requests/{request_id}/attachments/{attachment_id}"


def build_new_request_email(
    *,
    request: RequestRow,
    attachments: Sequence[AttachmentRow] = (),
    settings: Settings | None = None,
) -> EmailMessage:
    if settings is None:
        settings = get_settings()

    clean_subject = _clean_header(request.subject)
    help_label = HELP_TYPE_LABELS.get(request.help_type, request.help_type)

    lines = [
        f"New support request #{request.id}",
        "",
        f"From: {request.requester_name} <{request.requester_email}>",
        f"Type: {help_label}",
        f"Category: {request.category}",
        f"Subject: {clean_subject}",
        "",
        request.description,
    ]

    if attachments:
        lines.append("")
        lines.append("Attachment(s):")
        for att in attachments:
            size_kb = max(1, round(att.size_bytes / 1024))
            lines.append(f"- {att.filename} ({size_kb} KB)")

    lines.append("")
    lines.append(f"Open request: {request_link(settings.public_base_url, request.id)}")

    msg = EmailMessage()
    msg["Subject"] = f"[Request #{request.id}] {clean_subject}"
    from_addr = settings.smtp_from or settings.smtp_user or "noreply@localhost"
    msg["From"] = Address(addr_spec=from_addr)
    msg["To"] = Address(addr_spec=settings.support_email)
    msg.set_content("\n".join(lines))
    return msg


def build_staff_reply_email(
    *,
    request: RequestRow,
    reply: CommentRow,
    reply_attachments: Sequence[AttachmentRow] = (),
    original_attachments: Sequence[AttachmentRow] = (),
    settings: Settings | None = None,
) -> EmailMessage:
    if settings is None:
        settings = get_settings()

    clean_subject = _clean_header(request.subject)
    clean_author = _clean_header(reply.author_name)
    display_name = f"{clean_author} (WorldQuant BRAIN Support)"

    req_url = request_link(settings.public_base_url, request.id)
    first_line = (
        f"Your request ({request.id}) has been updated. "
        f"To view the conversation or add a comment, open: {req_url}"
    )

    lines = [
        first_line,
        "",
        SEPARATOR,
        "",
        display_name,
        format_when(reply.created_at),
        "",
        reply.body,
    ]

    if reply_attachments:
        lines.append("")
        lines.append("Attachment(s):")
        for att in reply_attachments:
            att_url = attachment_link(settings.public_base_url, request.id, att.id)
            lines.append(f"- {att.filename}: {att_url}")

    lines.append("")
    lines.append(SEPARATOR)
    lines.append("")
    lines.append(request.requester_name)
    lines.append(format_when(request.created_at))
    lines.append("")
    lines.append(request.description)

    if original_attachments:
        lines.append("")
        lines.append("Attachment(s):")
        for att in original_attachments:
            att_url = attachment_link(settings.public_base_url, request.id, att.id)
            lines.append(f"- {att.filename}: {att_url}")

    msg = EmailMessage()
    msg["Subject"] = f"[Request #{request.id}] {clean_subject}"
    from_addr = settings.smtp_from or settings.smtp_user or "noreply@localhost"
    msg["From"] = Address(display_name=display_name, addr_spec=from_addr)
    msg["To"] = Address(addr_spec=request.requester_email)
    msg.set_content("\n".join(lines))
    return msg


class Mailer(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class SmtpMailer:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def send(self, message: EmailMessage) -> None:
        host = self.settings.smtp_host
        user = self.settings.smtp_user
        if not host or not user:
            logger.warning(
                "SMTP is not configured (smtp_host or smtp_user is empty); skipping mail send"
            )
            return

        with smtplib.SMTP(host, self.settings.smtp_port, timeout=15) as client:
            client.starttls()
            if user:
                client.login(user, self.settings.smtp_password)
            client.send_message(message)


def send_safely(mailer: Any, message: EmailMessage) -> None:
    try:
        mailer.send(message)
    except Exception:
        logger.exception("support mail send failed")


@lru_cache
def get_mailer() -> SmtpMailer:
    return SmtpMailer(get_settings())
