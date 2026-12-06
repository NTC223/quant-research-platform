import re
from typing import Annotated, Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.v1.endpoints.users import get_current_user
from app.db import community_comments as comments_repo
from app.db import community_posts as posts_repo
from app.db import community_profiles as profiles_repo
from app.db import community_search as search_repo
from app.db import community_topics as topics_repo
from app.db import community_votes as votes_repo
from app.db import profile as user_profile_repo
from app.db import users as users_repo
from app.db.pool import get_conn
from app.db.users import UserRow as User
from app.schemas.community import (
    ActivityListResponse,
    CommentCreate,
    CommentListResponse,
    CommentResponse,
    CommentUpdate,
    PostCreate,
    PostListResponse,
    PostResponse,
    PostUpdate,
    SiteActivityItemResponse,
    SiteActivityListResponse,
    TopicListResponse,
    UserProfileResponse,
    VoteResponse,
    to_activity_response,
    to_comment_response,
    to_post_response,
)
from app.schemas.community_search import (
    SearchResponse,
    SearchResultItem,
    SearchTopicCount,
    SearchTypeCounts,
)

router = APIRouter()


def _parse_id_prefix(slug: str) -> int:
    m = re.match(r"^(\d+)", slug)
    if not m:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return int(m.group(1))


def _require_owner_or_admin(owner_id: int, current_user: User, detail: str) -> None:
    if owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


@router.get("/topics", response_model=TopicListResponse)
async def list_topics_endpoint(
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> TopicListResponse:
    items = await topics_repo.list_topics(db)
    return TopicListResponse(items=items)


@router.get("/topics/{topic_slug}/posts", response_model=PostListResponse)
async def list_topic_posts(
    topic_slug: str,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    sort: Literal["newest", "activity", "votes", "comments"] = "newest",
    order: Literal["asc", "desc"] = "desc",
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> PostListResponse:
    topic_id = _parse_id_prefix(topic_slug)
    topic = await topics_repo.get_topic(db, topic_id)
    if topic is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    skip = (page - 1) * size
    items = await posts_repo.list_posts(
        db, topic_id=topic_id, viewer_id=current_user.id,
        sort=sort, order=order, skip=skip, limit=size,
    )
    total = await posts_repo.count_posts(db, topic_id=topic_id)
    pages = (total + size - 1) // size if total > 0 else 1
    return PostListResponse(
        items=[to_post_response(p) for p in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/posts", response_model=PostListResponse)
async def list_all_posts(
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    sort: Literal["newest", "activity", "votes", "comments"] = "newest",
    order: Literal["asc", "desc"] = "desc",
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> PostListResponse:
    skip = (page - 1) * size
    items = await posts_repo.list_posts(
        db, viewer_id=current_user.id, sort=sort, order=order, skip=skip, limit=size,
    )
    total = await posts_repo.count_posts(db)
    pages = (total + size - 1) // size if total > 0 else 1
    return PostListResponse(
        items=[to_post_response(p) for p in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.post("/topics/{topic_slug}/posts", response_model=PostResponse, status_code=status.HTTP_201_CREATED)
async def create_topic_post(
    topic_slug: str,
    body: PostCreate,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> PostResponse:
    topic_id = _parse_id_prefix(topic_slug)
    topic = await topics_repo.get_topic(db, topic_id)
    if topic is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    created = await posts_repo.create_post(
        db, topic_id=topic_id, author_id=current_user.id, title=body.title, body=body.body,
    )
    return to_post_response(created)


@router.get("/posts/{post_slug}", response_model=PostResponse)
async def get_post_detail(
    post_slug: str,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> PostResponse:
    post_id = _parse_id_prefix(post_slug)
    post = await posts_repo.get_post_for_reader(db, post_id, current_user.id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    return to_post_response(post)


@router.patch("/posts/{post_slug}", response_model=PostResponse)
async def update_post_endpoint(
    post_slug: str,
    body: PostUpdate,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> PostResponse:
    post_id = _parse_id_prefix(post_slug)
    post = await posts_repo.get_post(db, post_id, current_user.id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    _require_owner_or_admin(post.author_id, current_user, "Not authorized to update this post")
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    updated = await posts_repo.update_post(db, post_id, current_user.id, changes)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    return to_post_response(updated)


@router.delete("/posts/{post_slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post_endpoint(
    post_slug: str,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> None:
    post_id = _parse_id_prefix(post_slug)
    post = await posts_repo.get_post(db, post_id, current_user.id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    _require_owner_or_admin(post.author_id, current_user, "Not authorized to delete this post")
    await posts_repo.delete_post(db, post_id, current_user.id)


@router.get("/posts/{post_slug}/comments", response_model=CommentListResponse)
async def list_post_comments(
    post_slug: str,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    sort: Literal["date", "votes"] = "date",
    order: Literal["asc", "desc"] = "asc",
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> CommentListResponse:
    post_id = _parse_id_prefix(post_slug)
    post = await posts_repo.get_post(db, post_id, current_user.id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    skip = (page - 1) * size
    items = await comments_repo.list_comments(
        db, post_id=post_id, viewer_id=current_user.id,
        sort=sort, order=order, skip=skip, limit=size,
    )
    total = await comments_repo.count_comments(db, post_id=post_id)
    pages = (total + size - 1) // size if total > 0 else 1
    return CommentListResponse(
        items=[to_comment_response(c) for c in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.post("/posts/{post_slug}/comments", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
async def create_post_comment(
    post_slug: str,
    body: CommentCreate,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> CommentResponse:
    post_id = _parse_id_prefix(post_slug)
    post = await posts_repo.get_post(db, post_id, current_user.id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    created = await comments_repo.create_comment(db, post_id=post_id, author_id=current_user.id, body=body.body)
    return to_comment_response(created)


@router.patch("/comments/{comment_id}", response_model=CommentResponse)
async def update_comment_endpoint(
    comment_id: int,
    body: CommentUpdate,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> CommentResponse:
    comment = await comments_repo.get_comment(db, comment_id, current_user.id)
    if comment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    _require_owner_or_admin(comment.author_id, current_user, "Not authorized to update this comment")
    updated = await comments_repo.update_comment(db, comment_id, current_user.id, body.body)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    return to_comment_response(updated)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment_endpoint(
    comment_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> None:
    comment = await comments_repo.get_comment(db, comment_id, current_user.id)
    if comment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    _require_owner_or_admin(comment.author_id, current_user, "Not authorized to delete this comment")
    await comments_repo.delete_comment(db, comment_id, current_user.id)


@router.post("/posts/{post_slug}/vote", response_model=VoteResponse)
async def vote_post_endpoint(
    post_slug: str,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> VoteResponse:
    post_id = _parse_id_prefix(post_slug)
    post = await posts_repo.get_post(db, post_id, current_user.id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    await votes_repo.vote_post(db, post_id, current_user.id)
    updated = await posts_repo.get_post(db, post_id, current_user.id)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    return VoteResponse(vote_count=updated.vote_count, voted_by_me=updated.voted_by_me)


@router.delete("/posts/{post_slug}/vote", response_model=VoteResponse)
async def unvote_post_endpoint(
    post_slug: str,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> VoteResponse:
    post_id = _parse_id_prefix(post_slug)
    post = await posts_repo.get_post(db, post_id, current_user.id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    await votes_repo.unvote_post(db, post_id, current_user.id)
    updated = await posts_repo.get_post(db, post_id, current_user.id)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    return VoteResponse(vote_count=updated.vote_count, voted_by_me=updated.voted_by_me)


@router.post("/comments/{comment_id}/vote", response_model=VoteResponse)
async def vote_comment_endpoint(
    comment_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> VoteResponse:
    comment = await comments_repo.get_comment(db, comment_id, current_user.id)
    if comment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    await votes_repo.vote_comment(db, comment_id, current_user.id)
    updated = await comments_repo.get_comment(db, comment_id, current_user.id)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    return VoteResponse(vote_count=updated.vote_count, voted_by_me=updated.voted_by_me)


@router.delete("/comments/{comment_id}/vote", response_model=VoteResponse)
async def unvote_comment_endpoint(
    comment_id: int,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> VoteResponse:
    comment = await comments_repo.get_comment(db, comment_id, current_user.id)
    if comment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    await votes_repo.unvote_comment(db, comment_id, current_user.id)
    updated = await comments_repo.get_comment(db, comment_id, current_user.id)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    return VoteResponse(vote_count=updated.vote_count, voted_by_me=updated.voted_by_me)


@router.get("/users/{username}", response_model=UserProfileResponse)
async def get_user_profile(
    username: str,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> UserProfileResponse:
    target = await users_repo.get_user_by_username(db, username)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    stats = await profiles_repo.get_profile_stats(db, target.id)
    target_name = await db.fetchval(
        "select case when show_name then nullif(trim(concat_ws(' ', first_name, last_name)), '') end "
        "from auth.user_profiles where user_id = $1",
        target.id,
    )
    return UserProfileResponse(
        username=target.username,
        full_name=target_name,
        member_since=target.created_at,
        last_activity_at=stats.last_activity_at,
        post_count=stats.post_count,
        comment_count=stats.comment_count,
        vote_count=stats.vote_count,
        photo_url=await user_profile_repo.public_photo_url(db, target.id),
    )


@router.get("/users/{username}/activity", response_model=ActivityListResponse)
async def get_user_activity(
    username: str,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    kind: Literal["post", "comment"] | None = None,
    sort: Literal["recent", "newest", "votes", "comments"] = "newest",
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> ActivityListResponse:
    target = await users_repo.get_user_by_username(db, username)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    skip = (page - 1) * size
    items = await profiles_repo.list_user_activity(
        db, target.id, kind=kind, sort=sort, skip=skip, limit=size, viewer_id=current_user.id,
    )
    total = await profiles_repo.count_user_activity(db, target.id, kind=kind, viewer_id=current_user.id)
    pages = (total + size - 1) // size if total > 0 else 1
    return ActivityListResponse(
        items=[to_activity_response(i) for i in items], total=total, page=page, size=size, pages=pages,
    )


@router.get("/activity", response_model=SiteActivityListResponse)
async def get_site_activity(
    limit: Annotated[int, Query(ge=1, le=100)] = 5,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> SiteActivityListResponse:
    items = await profiles_repo.list_site_activity(db, limit=limit)
    return SiteActivityListResponse(items=[SiteActivityItemResponse.model_validate(i) for i in items])


@router.get("/users/{username}/posts", response_model=PostListResponse)
async def get_user_posts(
    username: str,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> PostListResponse:
    target = await users_repo.get_user_by_username(db, username)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    skip = (page - 1) * size
    items = await posts_repo.list_posts_by_author(
        db, author_id=target.id, viewer_id=current_user.id, skip=skip, limit=size,
    )
    total = await posts_repo.count_posts_by_author(db, author_id=target.id, viewer_id=current_user.id)
    pages = (total + size - 1) // size if total > 0 else 1
    return PostListResponse(
        items=[to_post_response(p) for p in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/users/{username}/comments", response_model=CommentListResponse)
async def get_user_comments(
    username: str,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> CommentListResponse:
    target = await users_repo.get_user_by_username(db, username)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    skip = (page - 1) * size
    items = await comments_repo.list_comments_by_author(
        db, author_id=target.id, viewer_id=current_user.id, skip=skip, limit=size,
    )
    total = await comments_repo.count_comments_by_author(db, author_id=target.id, viewer_id=current_user.id)
    pages = (total + size - 1) // size if total > 0 else 1
    return CommentListResponse(
        items=[to_comment_response(c) for c in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/search", response_model=SearchResponse)
async def search_community(
    q: Annotated[str, Query(min_length=1, max_length=255)],
    type_: Annotated[Literal["all", "articles", "community"], Query(alias="type")] = "all",
    topic_id: Annotated[int | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> SearchResponse:
    article_total = await search_repo.count_articles_matching(db, q)
    community_total = await search_repo.count_posts_matching(db, q, topic_id=None)
    topic_rows = await search_repo.topic_match_counts(db, q)

    skip = (page - 1) * size
    total = await search_repo.count_combined(db, q, type_filter=type_, topic_id=topic_id)
    rows = await search_repo.search_combined(
        db, q, type_filter=type_, topic_id=topic_id, skip=skip, limit=size,
    )
    pages = (total + size - 1) // size if total > 0 else 1

    return SearchResponse(
        query=q,
        type_counts=SearchTypeCounts(
            all=article_total + community_total, articles=article_total, community=community_total,
        ),
        topic_counts=[SearchTopicCount(**r) for r in topic_rows],
        items=[SearchResultItem.model_validate(r) for r in rows],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )

