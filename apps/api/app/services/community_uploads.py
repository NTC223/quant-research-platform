import re
import uuid
from functools import lru_cache
from typing import Protocol

import boto3
from botocore.exceptions import ClientError

from app.core.config import get_settings

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
CONTENT_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}
UPLOAD_NAME_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(png|jpg|gif|webp)"
)


def detect_image_ext(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def new_upload_name(ext: str) -> str:
    return f"{uuid.uuid4()}.{ext}"


class UploadStore(Protocol):
    def put(self, name: str, data: bytes, content_type: str) -> None: ...

    def get(self, name: str) -> bytes | None: ...

    def delete(self, name: str) -> None: ...


class S3UploadStore:
    def __init__(self, client, bucket: str):
        self._client = client
        self._bucket = bucket

    def put(self, name: str, data: bytes, content_type: str) -> None:
        self._client.put_object(
            Bucket=self._bucket, Key=name, Body=data, ContentType=content_type
        )

    def get(self, name: str) -> bytes | None:
        try:
            obj = self._client.get_object(Bucket=self._bucket, Key=name)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                return None
            raise
        return obj["Body"].read()

    def delete(self, name: str) -> None:
        try:
            self._client.delete_object(Bucket=self._bucket, Key=name)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                return
            raise


def build_store(bucket: str) -> S3UploadStore:
    s = get_settings()
    scheme = "https" if s.s3_secure else "http"
    client = boto3.client(
        "s3",
        endpoint_url=f"{scheme}://{s.s3_endpoint}",
        aws_access_key_id=s.s3_access_key,
        aws_secret_access_key=s.s3_secret_key,
        region_name="us-east-1",
    )
    return S3UploadStore(client, bucket)


@lru_cache
def get_upload_store() -> UploadStore:
    s = get_settings()
    return build_store(s.community_uploads_bucket)
