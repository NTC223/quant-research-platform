import logging
from datetime import datetime, timezone

import pytest

from app.core.config import Settings
from app.db.support_requests import AttachmentRow, CommentRow, RequestRow
from app.services import support_mail as sm

T0 = datetime(2026, 10, 5, 0, 1, tzinfo=timezone.utc)
T1 = datetime(2026, 10, 1, 23, 20, tzinfo=timezone.utc)


def _settings(**over):
    base = dict(
        support_email="support@example.com", smtp_host="smtp.example.com", smtp_port=587,
        smtp_user="bot@example.com", smtp_password="pw", smtp_from="",
        public_base_url="https://app.example.com/",
    )
    base.update(over)
    return Settings(**base)


def _request(**over):
    base = dict(
        id=52613, requester_id=7, requester_username="tn75604", requester_email="tn75604@example.com",
        requester_name="TN75604", subject="OS Testing Status stuck", description="Dear team,\nplease check.",
        help_type="bug", category="Alphas / Super alphas", status="open", priority=None,
        assignee_id=None, assignee_username=None, created_at=T1, updated_at=T1, last_activity_at=T1,
    )
    base.update(over)
    return RequestRow(**base)


def _att(i, name, size=2048, comment_id=None):
    return AttachmentRow(id=i, request_id=52613, comment_id=comment_id, uploader_id=7,
                         object_key=f"k{i}.png", filename=name, content_type="image/png",
                         size_bytes=size, created_at=T1)


def _reply(**over):
    base = dict(id=9, request_id=52613, author_id=3, author_username="nl41370",
                author_name="NL41370", author_is_staff=True, body="Thank you for the report.",
                created_at=T0)
    base.update(over)
    return CommentRow(**base)


def test_settings_defaults():
    s = Settings()
    assert s.support_email == "nth.cong.2004@gmail.com"
    assert s.smtp_host == "" and s.smtp_port == 587
    assert s.public_base_url == "http://localhost:8080"


def test_helpers():
    assert sm.format_when(T0) == "Oct 05, 2026, 12:01 AM UTC"
    assert sm.request_link("https://app.example.com/", 5) == "https://app.example.com/community/requests/5"
    assert sm.attachment_link("https://app.example.com", 5, 9) == "https://app.example.com/api/v1/requests/5/attachments/9"


def test_new_request_email_goes_to_support_with_all_details():
    msg = sm.build_new_request_email(
        request=_request(), attachments=[_att(1, "os_status.png", 100 * 1024)], settings=_settings(),
    )
    assert msg["To"].addresses[0].addr_spec == "support@example.com"
    assert msg["From"].addresses[0].addr_spec == "bot@example.com"
    assert msg["Subject"] == "[Request #52613] OS Testing Status stuck"
    assert not msg.is_multipart() and msg.get_content_type() == "text/plain"
    body = msg.get_content()
    for needle in (
        "TN75604 <tn75604@example.com>", "I want to report a bug", "Alphas / Super alphas",
        "OS Testing Status stuck", "Dear team,\nplease check.", "os_status.png",
        "https://app.example.com/community/requests/52613",
    ):
        assert needle in body, needle


def test_new_request_email_uses_smtp_from_when_set():
    msg = sm.build_new_request_email(request=_request(), attachments=[],
                                     settings=_settings(smtp_from="noreply@example.com"))
    assert msg["From"].addresses[0].addr_spec == "noreply@example.com"


def test_staff_reply_email_layout_like_the_zendesk_sample():
    msg = sm.build_staff_reply_email(
        request=_request(), reply=_reply(), reply_attachments=[_att(5, "fix.png", comment_id=9)],
        original_attachments=[_att(1, "os_status.png")], settings=_settings(),
    )
    assert msg["To"].addresses[0].addr_spec == "tn75604@example.com"
    assert msg["Subject"] == "[Request #52613] OS Testing Status stuck"
    frm = msg["From"].addresses[0]
    assert frm.display_name == "NL41370 (WorldQuant BRAIN Support)"
    assert frm.addr_spec == "bot@example.com"

    body = msg.get_content()
    first = body.splitlines()[0]
    assert first == (
        "Your request (52613) has been updated. To view the conversation or add a comment, open: "
        "https://app.example.com/community/requests/52613"
    )
    i_reply = body.index("Thank you for the report.")
    i_sep = body.index(sm.SEPARATOR, i_reply)
    i_orig = body.index("Dear team,")
    assert i_reply < i_sep < i_orig
    assert "NL41370 (WorldQuant BRAIN Support)" in body and "Oct 05, 2026, 12:01 AM UTC" in body
    assert "TN75604" in body[i_sep:] and "Oct 01, 2026, 11:20 PM UTC" in body
    assert body.count("Attachment(s)") == 2
    assert "fix.png: https://app.example.com/api/v1/requests/52613/attachments/5" in body
    assert "os_status.png: https://app.example.com/api/v1/requests/52613/attachments/1" in body
    assert "reply to this email" not in body.lower()


def test_staff_reply_email_omits_attachment_section_when_none():
    msg = sm.build_staff_reply_email(request=_request(), reply=_reply(), reply_attachments=[],
                                     original_attachments=[], settings=_settings())
    assert "Attachment(s)" not in msg.get_content()


def test_header_injection_is_neutralised():
    req = _request(subject="a\r\nBcc: evil@example.com")
    msg = sm.build_new_request_email(request=req, attachments=[], settings=_settings())
    assert "\n" not in msg["Subject"] and msg["Bcc"] is None
    reply = _reply(author_name="Bad\r\nBcc: evil@example.com")
    msg2 = sm.build_staff_reply_email(request=_request(), reply=reply, reply_attachments=[],
                                      original_attachments=[], settings=_settings())
    assert msg2["Bcc"] is None
    assert "\n" not in msg2["From"].addresses[0].display_name


class _FakeSMTP:
    instances: list = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.calls = host, port, []
        _FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, *a, **k):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.calls.append(("send", msg["To"].addresses[0].addr_spec))


@pytest.fixture(autouse=True)
def _reset_smtp(monkeypatch):
    _FakeSMTP.instances.clear()
    monkeypatch.setattr(sm.smtplib, "SMTP", _FakeSMTP)


def test_smtp_mailer_sends_over_starttls_with_login():
    s = _settings()
    msg = sm.build_new_request_email(request=_request(), attachments=[], settings=s)
    sm.SmtpMailer(s).send(msg)
    (smtp,) = _FakeSMTP.instances
    assert (smtp.host, smtp.port) == ("smtp.example.com", 587)
    assert smtp.calls == ["starttls", ("login", "bot@example.com", "pw"), ("send", "support@example.com")]


def test_smtp_mailer_does_nothing_when_not_configured(caplog):
    s = _settings(smtp_host="")
    msg = sm.build_new_request_email(request=_request(), attachments=[], settings=s)
    with caplog.at_level(logging.WARNING):
        sm.SmtpMailer(s).send(msg)
    assert _FakeSMTP.instances == []
    assert any("not configured" in r.message.lower() for r in caplog.records)


def test_send_safely_swallows_errors_and_logs(caplog):
    class Boom:
        def send(self, message):
            raise RuntimeError("smtp down")

    msg = sm.build_new_request_email(request=_request(), attachments=[], settings=_settings())
    with caplog.at_level(logging.ERROR):
        sm.send_safely(Boom(), msg)
    assert any("smtp down" in (r.exc_text or "") or "smtp down" in r.message for r in caplog.records)
