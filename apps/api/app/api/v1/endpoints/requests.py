import logging
from typing import Annotated, Any

import anyio
import asyncpg
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status as http_status,
)
from starlette.concurrency import run_in_threadpool

from app.api.v1.endpoints.users import get_current_user
from app.core.config import Settings, get_settings
from app.db import support_requests
from app.db import web_staff_audit as audit_repo
from app.db.pool import get_conn
from app.db.users import UserRow as User
from app.schemas.requests import (
    AttachmentResponse,
    Category,
    HelpType,
    RequestCommentResponse,
    RequestDetail,
    RequestListResponse,
    RequestStatus,
    RequestSummary,
)
from app.services import request_attachments as ra
from app.services import support_mail as sm

logger = logging.getLogger(__name__)

router = APIRouter()


def _to_attachment_response(att: support_requests.AttachmentRow) -> AttachmentResponse:
    return AttachmentResponse(
        id=att.id,
        filename=att.filename,
        content_type=att.content_type,
        size_bytes=att.size_bytes,
        created_at=att.created_at,
        url=f"/api/v1/requests/{att.request_id}/attachments/{att.id}",
    )


async def _load_for_viewer(
    conn: asyncpg.Connection,
    request_id: int,
    user: User,
) -> support_requests.RequestRow:
    row = await support_requests.get_request(conn, request_id)
    if row is None or (row.requester_id != user.id and not await support_requests.is_staff(conn, user.id)):
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Not found")
    return row


async def _validate_and_read_files(
    files: list[UploadFile] | None,
) -> list[tuple[str, str, bytes]]:
    if not files:
        return []

    if len(files) > ra.MAX_FILES:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Too many files: maximum {ra.MAX_FILES} allowed",
        )

    prepared: list[tuple[str, str, bytes]] = []
    for f in files:
        filename = f.filename or ""
        try:
            ext = ra.check_extension(filename)
        except ra.AttachmentError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

        data = await f.read(ra.MAX_FILE_BYTES + 1)
        if len(data) == 0:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"File '{filename}' is empty",
            )
        if len(data) > ra.MAX_FILE_BYTES:
            raise HTTPException(
                status_code=http_status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File '{filename}' exceeds maximum allowed size of 10 MB",
            )

        clean_name = ra.sanitize_filename(filename)
        prepared.append((clean_name, ext, data))

    return prepared


async def _store_attachments(
    conn: asyncpg.Connection,
    store: ra.community_uploads.UploadStore,
    *,
    request_id: int,
    comment_id: int | None,
    uploader_id: int,
    files_data: list[tuple[str, str, bytes]],
) -> list[support_requests.AttachmentRow]:
    uploaded_keys: list[str] = []
    created_rows: list[support_requests.AttachmentRow] = []
    try:
        for filename, ext, data in files_data:
            key = ra.new_object_key(ext)
            content_type = ra.ALLOWED_TYPES[ext]
            row = await support_requests.add_attachment(
                conn,
                request_id=request_id,
                comment_id=comment_id,
                uploader_id=uploader_id,
                object_key=key,
                filename=filename,
                content_type=content_type,
                size_bytes=len(data),
            )
            created_rows.append(row)
            await run_in_threadpool(store.put, key, data, content_type)
            uploaded_keys.append(key)
        return created_rows
    except BaseException as exc:
        with anyio.CancelScope(shield=True):
            for k in uploaded_keys:
                try:
                    await run_in_threadpool(store.delete, k)
                except Exception:
                    logger.exception("Failed to delete orphaned attachment object: %s", k)
        if not isinstance(exc, Exception):
            raise
        raise HTTPException(
            status_code=http_status.HTTP_502_BAD_GATEWAY,
            detail="Could not store attachment",
        ) from exc


@router.post("", response_model=RequestDetail, status_code=http_status.HTTP_201_CREATED)
async def create_new_request(
    help_type: Annotated[HelpType, Form(...)],
    category: Annotated[Category, Form(...)],
    subject: Annotated[str, Form(...)],
    description: Annotated[str, Form(...)],
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(default=[]),
    db: asyncpg.Connection = Depends(get_conn),
    store: ra.community_uploads.UploadStore = Depends(ra.get_attachment_store),
    mailer: Any = Depends(sm.get_mailer),
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> RequestDetail:
    clean_subject = subject.strip()
    if not clean_subject:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Subject cannot be empty",
        )
    if len(clean_subject) > 255:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Subject cannot exceed 255 characters",
        )

    clean_description = description.strip()
    if not clean_description:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Description cannot be empty",
        )

    files_data = await _validate_and_read_files(files)

    async with db.transaction():
        req_row = await support_requests.create_request(
            db,
            requester_id=current_user.id,
            help_type=help_type,
            category=category,
            subject=clean_subject,
            description=clean_description,
        )
        created_attachments = await _store_attachments(
            db,
            store,
            request_id=req_row.id,
            comment_id=None,
            uploader_id=current_user.id,
            files_data=files_data,
        )

    try:
        email_msg = sm.build_new_request_email(
            request=req_row,
            attachments=created_attachments,
            settings=settings,
        )
        background_tasks.add_task(sm.send_safely, mailer, email_msg)
    except Exception:
        logger.exception("Failed to build new request email for request #%s", req_row.id)

    att_responses = [_to_attachment_response(a) for a in created_attachments]

    return RequestDetail(
        id=req_row.id,
        subject=req_row.subject,
        description=req_row.description,
        help_type=req_row.help_type,
        category=req_row.category,
        status=req_row.status,
        priority=req_row.priority,
        requester_id=req_row.requester_id,
        requester_username=req_row.requester_username,
        requester_name=req_row.requester_name,
        assignee_username=req_row.assignee_username,
        created_at=req_row.created_at,
        updated_at=req_row.updated_at,
        last_activity_at=req_row.last_activity_at,
        attachments=att_responses,
        comments=[],
    )


@router.get("", response_model=RequestListResponse)
async def list_my_requests(
    status: Annotated[RequestStatus | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> RequestListResponse:
    skip = (page - 1) * size
    total = await support_requests.count_requests_by_requester(
        db,
        requester_id=current_user.id,
        status=status,
        q=q,
    )
    rows = await support_requests.list_requests_by_requester(
        db,
        requester_id=current_user.id,
        status=status,
        q=q,
        skip=skip,
        limit=size,
    )
    pages = (total + size - 1) // size if total > 0 else 1
    items = [
        RequestSummary(
            id=r.id,
            subject=r.subject,
            status=r.status,
            created_at=r.created_at,
            last_activity_at=r.last_activity_at,
        )
        for r in rows
    ]
    return RequestListResponse(
        items=items,
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/{request_id}", response_model=RequestDetail)
async def get_request_detail(
    request_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> RequestDetail:
    req = await _load_for_viewer(db, request_id, current_user)
    comments = await support_requests.list_comments(db, request_id)
    attachments = await support_requests.list_attachments(db, request_id)

    req_attachments = [
        _to_attachment_response(a)
        for a in attachments
        if a.comment_id is None
    ]

    comment_responses = [
        RequestCommentResponse(
            id=c.id,
            author_id=c.author_id,
            author_username=c.author_username,
            author_name=c.author_name,
            is_staff=c.author_is_staff,
            body=c.body,
            created_at=c.created_at,
            attachments=[
                _to_attachment_response(a)
                for a in attachments
                if a.comment_id == c.id
            ],
        )
        for c in comments
    ]

    return RequestDetail(
        id=req.id,
        subject=req.subject,
        description=req.description,
        help_type=req.help_type,
        category=req.category,
        status=req.status,
        priority=req.priority,
        requester_id=req.requester_id,
        requester_username=req.requester_username,
        requester_name=req.requester_name,
        assignee_username=req.assignee_username,
        created_at=req.created_at,
        updated_at=req.updated_at,
        last_activity_at=req.last_activity_at,
        attachments=req_attachments,
        comments=comment_responses,
    )


@router.post("/{request_id}/comments", response_model=RequestCommentResponse, status_code=http_status.HTTP_201_CREATED)
async def add_comment_to_request(
    request_id: int,
    body: Annotated[str, Form(...)],
    background_tasks: BackgroundTasks,
    status: Annotated[RequestStatus | None, Form()] = None,
    files: list[UploadFile] = File(default=[]),
    db: asyncpg.Connection = Depends(get_conn),
    store: ra.community_uploads.UploadStore = Depends(ra.get_attachment_store),
    mailer: Any = Depends(sm.get_mailer),
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> RequestCommentResponse:
    await _load_for_viewer(db, request_id, current_user)

    clean_body = body.strip()
    if not clean_body:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Comment body cannot be empty",
        )

    files_data = await _validate_and_read_files(files)

    async with db.transaction():
        comment_row = await support_requests.add_comment(
            db,
            request_id=request_id,
            author_id=current_user.id,
            body=clean_body,
            status=status,
        )
        created_attachments = await _store_attachments(
            db,
            store,
            request_id=request_id,
            comment_id=comment_row.id,
            uploader_id=current_user.id,
            files_data=files_data,
        )
        if comment_row.author_is_staff:
            await audit_repo.record(
                db,
                actor_user_id=current_user.id,
                actor_kind="staff",
                action="request.reply",
                target_type="support_request",
                target_id=request_id,
                after={"comment_id": comment_row.id, "status": status or "awaiting_reply"},
            )

    if comment_row.author_is_staff:
        try:
            all_attachments = await support_requests.list_attachments(db, request_id)
            original_attachments = [a for a in all_attachments if a.comment_id is None]
            current_req = await support_requests.get_request(db, request_id)
            if current_req is not None:
                email_msg = sm.build_staff_reply_email(
                    request=current_req,
                    reply=comment_row,
                    reply_attachments=created_attachments,
                    original_attachments=original_attachments,
                    settings=settings,
                )
                background_tasks.add_task(sm.send_safely, mailer, email_msg)
        except Exception:
            logger.exception("Failed to build staff reply email for request #%s", request_id)

    att_responses = [_to_attachment_response(a) for a in created_attachments]

    return RequestCommentResponse(
        id=comment_row.id,
        author_id=comment_row.author_id,
        author_username=comment_row.author_username,
        author_name=comment_row.author_name,
        is_staff=comment_row.author_is_staff,
        body=comment_row.body,
        created_at=comment_row.created_at,
        attachments=att_responses,
    )


@router.get("/{request_id}/attachments/{attachment_id}")
async def download_attachment(
    request_id: int,
    attachment_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    store: ra.community_uploads.UploadStore = Depends(ra.get_attachment_store),
    current_user: User = Depends(get_current_user),
) -> Response:
    await _load_for_viewer(db, request_id, current_user)

    att = await support_requests.get_attachment(db, attachment_id)
    if att is None or att.request_id != request_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Attachment not found")

    data = await run_in_threadpool(store.get, att.object_key)
    if data is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Attachment data not found")

    ext = ra.extension_of(att.filename)
    media_type = ra.ALLOWED_TYPES.get(ext, att.content_type) if ext else att.content_type

    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": ra.content_disposition(att.filename),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )
