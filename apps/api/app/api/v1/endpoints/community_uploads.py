from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.api.v1.endpoints.users import get_current_user
from app.db.users import UserRow as User
from app.services.community_uploads import (
    CONTENT_TYPES,
    MAX_UPLOAD_BYTES,
    UPLOAD_NAME_RE,
    UploadStore,
    detect_image_ext,
    get_upload_store,
    new_upload_name,
)

router = APIRouter()

URL_PREFIX = "/api/v1/community/uploads"


class UploadResponse(BaseModel):
    url: str


@router.post("", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_image(
    file: UploadFile,
    store: Annotated[UploadStore, Depends(get_upload_store)],
    current_user: User = Depends(get_current_user),
) -> UploadResponse:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Image must be 5 MB or smaller")
    ext = detect_image_ext(data)
    if ext is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only png, jpeg, gif or webp images are allowed")
    name = new_upload_name(ext)
    await run_in_threadpool(store.put, name, data, CONTENT_TYPES[ext])
    return UploadResponse(url=f"{URL_PREFIX}/{name}")


@router.get("/{name}")
async def get_upload(
    name: str,
    store: Annotated[UploadStore, Depends(get_upload_store)],
    current_user: User = Depends(get_current_user),
) -> Response:
    if not UPLOAD_NAME_RE.fullmatch(name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    data = await run_in_threadpool(store.get, name)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return Response(
        content=data,
        media_type=CONTENT_TYPES[name.rsplit(".", 1)[1]],
        headers={
            "Cache-Control": "private, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Content-Disposition": "inline",
        },
    )
