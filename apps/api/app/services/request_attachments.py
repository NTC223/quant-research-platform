from functools import lru_cache
import re
import urllib.parse
import uuid

from app.core.config import get_settings
from app.services import community_uploads

MAX_FILES = 5
MAX_FILE_BYTES = 10 * 1024 * 1024

ALLOWED_TYPES: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "pdf": "application/pdf",
    "txt": "text/plain",
    "csv": "text/csv",
    "zip": "application/zip",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class AttachmentError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def sanitize_filename(name: str) -> str:
    base = re.split(r"[/\\]", name)[-1]
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", base)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or cleaned in (".", ".."):
        return "file"
    if len(cleaned) > 120:
        if "." in cleaned and not cleaned.startswith("."):
            stem, dot, ext = cleaned.rpartition(".")
            max_stem_len = 120 - len(ext) - 1
            if max_stem_len > 0:
                cleaned = stem[:max_stem_len] + "." + ext
            else:
                cleaned = cleaned[:120]
        else:
            cleaned = cleaned[:120]
    return cleaned


def extension_of(filename: str) -> str | None:
    if "." not in filename:
        return None
    if filename.startswith(".") and filename.count(".") == 1:
        return None
    stem, dot, ext = filename.rpartition(".")
    if not ext:
        return None
    return ext.lower()


def check_extension(filename: str) -> str:
    ext = extension_of(filename)
    if ext is None:
        raise AttachmentError(415, "File has no extension")
    if ext not in ALLOWED_TYPES:
        raise AttachmentError(415, f"File type not allowed: .{ext}")
    return ext


def new_object_key(ext: str) -> str:
    clean_ext = ext.lstrip(".")
    return f"{uuid.uuid4()}.{clean_ext}"


def content_disposition(filename: str) -> str:
    clean = filename.replace("\r", "").replace("\n", "")
    encoded = urllib.parse.quote(clean, safe="")
    fallback_chars = []
    for c in clean:
        if 32 <= ord(c) <= 126 and c not in ('"', "\\"):
            fallback_chars.append(c)
        else:
            fallback_chars.append("_")
    fallback = "".join(fallback_chars)
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{encoded}"


@lru_cache
def get_attachment_store() -> community_uploads.UploadStore:
    settings = get_settings()
    return community_uploads.build_store(settings.request_attachments_bucket)
