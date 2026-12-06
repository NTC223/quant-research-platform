from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from app.schemas.admins_moderation import REMOVAL_REASON_LABELS, RemovalReason

if TYPE_CHECKING:
    from app.db.community_comments import CommentRow
    from app.db.community_posts import PostRow


class RemovalInfo(BaseModel):
    reason: RemovalReason
    label: str
    note: str | None = None


class TopicResponse(BaseModel):
    id: int
    slug: str
    name: str
    description: str | None
    post_count: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TopicListResponse(BaseModel):
    items: list[TopicResponse]


class PostCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1)


class PostUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    body: str | None = Field(default=None, min_length=1)


class PostResponse(BaseModel):
    id: int
    topic_id: int
    author_id: int
    author_username: str
    title: str
    slug: str
    body: str
    comment_count: int
    vote_count: int
    voted_by_me: bool
    created_at: datetime
    updated_at: datetime
    last_activity_at: datetime
    pin_order: int | None = None
    removal: RemovalInfo | None = None

    model_config = {"from_attributes": True}


class PostListResponse(BaseModel):
    items: list[PostResponse]
    total: int
    page: int
    size: int
    pages: int


class CommentCreate(BaseModel):
    body: str = Field(min_length=1)


class CommentUpdate(BaseModel):
    body: str = Field(min_length=1)


class CommentResponse(BaseModel):
    id: int
    post_id: int
    author_id: int
    author_username: str
    body: str
    vote_count: int
    voted_by_me: bool
    created_at: datetime
    updated_at: datetime
    removal: RemovalInfo | None = None

    model_config = {"from_attributes": True}


class CommentListResponse(BaseModel):
    items: list[CommentResponse]
    total: int
    page: int
    size: int
    pages: int


class VoteResponse(BaseModel):
    vote_count: int
    voted_by_me: bool


class UserProfileResponse(BaseModel):
    username: str
    full_name: str | None
    member_since: datetime
    last_activity_at: datetime | None
    post_count: int
    comment_count: int
    vote_count: int
    photo_url: str | None = None

    model_config = {"from_attributes": True}


class ActivityItemResponse(BaseModel):
    kind: str
    item_id: int
    post_id: int
    post_title: str
    topic_id: int
    topic_name: str
    vote_count: int
    post_comment_count: int
    created_at: datetime
    updated_at: datetime
    body_excerpt: str
    removal: RemovalInfo | None = None

    model_config = {"from_attributes": True}


class ActivityListResponse(BaseModel):
    items: list[ActivityItemResponse]
    total: int
    page: int
    size: int
    pages: int


class SiteActivityItemResponse(BaseModel):
    kind: str
    item_id: int
    post_id: int
    post_title: str
    topic_id: int
    topic_name: str
    author_username: str
    vote_count: int
    post_comment_count: int
    created_at: datetime
    updated_at: datetime
    body_excerpt: str

    model_config = {"from_attributes": True}


class SiteActivityListResponse(BaseModel):
    items: list[SiteActivityItemResponse]


def to_post_response(row: PostRow | PostResponse) -> PostResponse:
    if isinstance(row, PostResponse):
        return row
    removal = None
    body = row.body
    if getattr(row, "removal_reason", None) is not None:
        reason: RemovalReason = row.removal_reason  # type: ignore
        label = REMOVAL_REASON_LABELS.get(reason, str(reason))
        removal = RemovalInfo(reason=reason, label=label, note=getattr(row, "removal_note", None))
        body = ""
    return PostResponse(
        id=row.id,
        topic_id=row.topic_id,
        author_id=row.author_id,
        author_username=row.author_username,
        title=row.title,
        slug=row.slug,
        body=body,
        comment_count=row.comment_count,
        vote_count=row.vote_count,
        voted_by_me=row.voted_by_me,
        pin_order=getattr(row, 'pin_order', None),
        created_at=row.created_at,
        updated_at=row.updated_at,
        last_activity_at=row.last_activity_at,
        removal=removal,
    )


def to_comment_response(row: CommentRow | CommentResponse) -> CommentResponse:
    if isinstance(row, CommentResponse):
        return row
    removal = None
    body = row.body
    if getattr(row, "removal_reason", None) is not None:
        reason: RemovalReason = row.removal_reason  # type: ignore
        label = REMOVAL_REASON_LABELS.get(reason, str(reason))
        removal = RemovalInfo(reason=reason, label=label, note=getattr(row, "removal_note", None))
        body = ""
    return CommentResponse(
        id=row.id,
        post_id=row.post_id,
        author_id=row.author_id,
        author_username=row.author_username,
        body=body,
        vote_count=row.vote_count,
        voted_by_me=row.voted_by_me,
        created_at=row.created_at,
        updated_at=row.updated_at,
        removal=removal,
    )


def _removal_info(row) -> RemovalInfo | None:
    reason = getattr(row, "removal_reason", None)
    if reason is None:
        return None
    label = REMOVAL_REASON_LABELS.get(reason, str(reason))
    return RemovalInfo(reason=reason, label=label, note=getattr(row, "removal_note", None))


def to_activity_response(row) -> ActivityItemResponse:
    return ActivityItemResponse(
        kind=row.kind,
        item_id=row.item_id,
        post_id=row.post_id,
        post_title=row.post_title,
        topic_id=row.topic_id,
        topic_name=row.topic_name,
        vote_count=row.vote_count,
        post_comment_count=row.post_comment_count,
        created_at=row.created_at,
        updated_at=row.updated_at,
        body_excerpt=row.body_excerpt,
        removal=_removal_info(row),
    )
