import re

import pytest

from app.services import community_uploads as cu
from app.services import request_attachments as ra


def test_limits_match_spec():
    assert ra.MAX_FILES == 5
    assert ra.MAX_FILE_BYTES == 10 * 1024 * 1024
    assert set(ra.ALLOWED_TYPES) == {
        "png", "jpg", "jpeg", "gif", "webp", "pdf", "txt", "csv", "zip", "doc", "docx", "xls", "xlsx",
    }
    assert ra.ALLOWED_TYPES["pdf"] == "application/pdf"
    assert ra.ALLOWED_TYPES["jpeg"] == ra.ALLOWED_TYPES["jpg"] == "image/jpeg"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\x\\report.pdf", "report.pdf"),
        ("a\x00b\n.png", "ab.png"),
        ("", "file"),
        (".", "file"),
        ("..", "file"),
        ("báo cáo.pdf", "báo cáo.pdf"),
        ("  spaced  name.txt ", "spaced name.txt"),
    ],
)
def test_sanitize_filename(raw, expected):
    assert ra.sanitize_filename(raw) == expected


def test_sanitize_filename_caps_length_but_keeps_extension():
    out = ra.sanitize_filename("a" * 300 + ".pdf")
    assert len(out) <= 120 and out.endswith(".pdf")


@pytest.mark.parametrize(
    ("name", "ext"),
    [("x.PNG", "png"), ("a.b.csv", "csv"), ("noext", None), (".hidden", None), ("archive.tar.gz", "gz")],
)
def test_extension_of(name, ext):
    assert ra.extension_of(name) == ext


@pytest.mark.parametrize("name", ["a.png", "A.PDF", "r.docx", "d.XLSX", "x.jpeg", "t.txt", "z.zip"])
def test_check_extension_accepts_allowed(name):
    assert ra.check_extension(name) == name.rsplit(".", 1)[1].lower()


@pytest.mark.parametrize("name", ["a.html", "a.svg", "a.exe", "a.js", "evil.png.exe", "noext", "a.tar.gz", "a.php"])
def test_check_extension_rejects_everything_else(name):
    with pytest.raises(ra.AttachmentError) as exc:
        ra.check_extension(name)
    assert exc.value.status_code == 415


def test_new_object_key_is_uuid_plus_extension():
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.pdf", ra.new_object_key("pdf"))
    assert ra.new_object_key("pdf") != ra.new_object_key("pdf")


def test_content_disposition_is_attachment_with_utf8_and_ascii_fallback():
    h = ra.content_disposition("báo cáo.pdf")
    assert h.startswith("attachment;")
    assert "filename*=UTF-8''b%C3%A1o%20c%C3%A1o.pdf" in h
    assert 'filename="b_o c_o.pdf"' in h


def test_content_disposition_cannot_be_broken_by_quotes_or_newlines():
    h = ra.content_disposition('a"b\r\nX-Evil: 1.pdf')
    assert "\r" not in h and "\n" not in h
    assert h.count('"') == 2


class _FakeClient:
    def __init__(self):
        self.calls = []

    def put_object(self, **kw):
        self.calls.append(("put", kw))

    def delete_object(self, **kw):
        self.calls.append(("delete", kw))


def test_build_store_uses_given_bucket_and_delete_calls_s3(monkeypatch):
    fake = _FakeClient()
    monkeypatch.setattr(cu.boto3, "client", lambda *a, **k: fake)
    store = cu.build_store("some-bucket")
    store.put("k.pdf", b"x", "application/pdf")
    store.delete("k.pdf")
    assert fake.calls == [
        ("put", {"Bucket": "some-bucket", "Key": "k.pdf", "Body": b"x", "ContentType": "application/pdf"}),
        ("delete", {"Bucket": "some-bucket", "Key": "k.pdf"}),
    ]


def test_get_attachment_store_uses_request_attachments_bucket(monkeypatch):
    seen = {}
    monkeypatch.setattr(cu, "build_store", lambda bucket: seen.setdefault("bucket", bucket) or object())
    ra.get_attachment_store.cache_clear()
    ra.get_attachment_store()
    ra.get_attachment_store.cache_clear()
    assert seen["bucket"] == "request-attachments"
