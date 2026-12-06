from __future__ import annotations

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.v1.endpoints.admins.deps import StaffContext, require_web_staff
from app.db import community_faq_admin as faq_repo
from app.db import web_staff_audit as audit_repo
from app.db.pool import get_conn
from app.schemas.admins_faq import (
    AdminArticleDetailResponse,
    AdminArticleListResponse,
    AdminArticleSummaryResponse,
    AdminCategoryListResponse,
    AdminCategoryResponse,
    ArticleCreate,
    ArticleUpdate,
    CategoryCreate,
    CategoryUpdate,
)

router = APIRouter()


def _category_to_audit_dict(row: faq_repo.AdminCategoryRow | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "slug": row.slug,
        "name": row.name,
        "description": row.description,
        "parent_id": row.parent_id,
        "sort_order": row.sort_order,
    }


def _article_to_audit_dict(row: faq_repo.ArticleRow | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "category_id": row.category_id,
        "slug": row.slug,
        "title": row.title,
        "body": row.body,
        "author_label": row.author_label,
        "helpful_count": row.helpful_count,
        "total_feedback_count": row.total_feedback_count,
        "read_minutes": row.read_minutes,
        "published_at": row.published_at.isoformat() if row.published_at else None,
        "is_promoted": row.is_promoted,
        "sort_order": row.sort_order,
    }


@router.get("/categories", response_model=AdminCategoryListResponse)
async def list_categories(
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminCategoryListResponse:
    rows = await faq_repo.list_all_categories(conn)
    return AdminCategoryListResponse(items=[AdminCategoryResponse.model_validate(r) for r in rows])


@router.post(
    "/categories",
    status_code=status.HTTP_201_CREATED,
    response_model=AdminCategoryResponse,
)
async def create_category(
    payload: CategoryCreate,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminCategoryResponse:
    slug = payload.slug or faq_repo.slugify(payload.name, default="category")
    existing = await faq_repo.get_category_by_slug(conn, slug)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Slug already in use",
        )

    if payload.parent_id is not None:
        parent = await faq_repo.get_category(conn, payload.parent_id)
        if parent is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Parent category does not exist",
            )

    new_cat = await faq_repo.create_category(
        conn,
        slug=slug,
        name=payload.name,
        description=payload.description,
        parent_id=payload.parent_id,
        sort_order=payload.sort_order,
    )

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="faq_category.create",
        target_type="faq_category",
        target_id=new_cat.id,
        before=None,
        after=_category_to_audit_dict(new_cat),
        reason=None,
    )
    return AdminCategoryResponse.model_validate(new_cat)


@router.patch("/categories/{id}", response_model=AdminCategoryResponse)
async def update_category(
    id: int,
    payload: CategoryUpdate,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminCategoryResponse:
    existing = await faq_repo.get_category(conn, id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found",
        )

    changes = payload.model_dump(exclude_unset=True)
    if "slug" in changes and changes["slug"] is not None:
        if changes["slug"] != existing.slug:
            dup = await faq_repo.get_category_by_slug(conn, changes["slug"])
            if dup is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Slug already in use",
                )

    if "parent_id" in changes and changes["parent_id"] is not None:
        parent_id = changes["parent_id"]
        parent = await faq_repo.get_category(conn, parent_id)
        if parent is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Parent category does not exist",
            )
        if await faq_repo.check_category_cycle(conn, id, parent_id):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Category cycle detected",
            )

    before_state = _category_to_audit_dict(existing)
    updated_cat = await faq_repo.update_category(conn, id, changes)
    after_state = _category_to_audit_dict(updated_cat)

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="faq_category.update",
        target_type="faq_category",
        target_id=id,
        before=before_state,
        after=after_state,
        reason=None,
    )
    return AdminCategoryResponse.model_validate(updated_cat)


@router.delete("/categories/{id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_category(
    id: int,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    existing = await faq_repo.get_category(conn, id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found",
        )

    if existing.child_count > 0 or existing.article_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Category is not empty",
        )

    before_state = _category_to_audit_dict(existing)
    await faq_repo.delete_category(conn, id)

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="faq_category.delete",
        target_type="faq_category",
        target_id=id,
        before=before_state,
        after=None,
        reason=None,
    )


@router.get("/articles", response_model=AdminArticleListResponse)
async def list_articles(
    category_id: int | None = Query(None, description="Lọc theo category"),
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminArticleListResponse:
    rows = await faq_repo.list_articles(conn, category_id=category_id)
    return AdminArticleListResponse(items=[AdminArticleSummaryResponse.model_validate(r) for r in rows])


@router.get("/articles/{id}", response_model=AdminArticleDetailResponse)
async def get_article(
    id: int,
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminArticleDetailResponse:
    row = await faq_repo.get_article(conn, id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Article not found",
        )
    return AdminArticleDetailResponse.model_validate(row)


@router.post(
    "/articles",
    status_code=status.HTTP_201_CREATED,
    response_model=AdminArticleDetailResponse,
)
async def create_article(
    payload: ArticleCreate,
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminArticleDetailResponse:
    category = await faq_repo.get_category(conn, payload.category_id)
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found",
        )

    slug = payload.slug or faq_repo.slugify(payload.title, default="article")
    dup = await faq_repo.get_article_by_category_and_slug(conn, payload.category_id, slug)
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Slug already in use",
        )

    author_label = (
        payload.author_label.strip()
        if payload.author_label and payload.author_label.strip()
        else staff.user.username
    )

    new_art = await faq_repo.create_article(
        conn,
        category_id=payload.category_id,
        slug=slug,
        title=payload.title,
        body=payload.body,
        author_label=author_label,
        read_minutes=payload.read_minutes,
        is_promoted=payload.is_promoted,
        sort_order=payload.sort_order,
    )

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="faq_article.create",
        target_type="faq_article",
        target_id=new_art.id,
        before=None,
        after=_article_to_audit_dict(new_art),
        reason=None,
    )
    return AdminArticleDetailResponse.model_validate(new_art)


@router.patch("/articles/{id}", response_model=AdminArticleDetailResponse)
async def update_article(
    id: int,
    payload: ArticleUpdate,
    staff: StaffContext = Depends(require_web_staff("moderator")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> AdminArticleDetailResponse:
    existing = await faq_repo.get_article(conn, id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Article not found",
        )

    changes = payload.model_dump(exclude_unset=True)
    target_category_id = changes.get("category_id", existing.category_id)
    if "category_id" in changes and changes["category_id"] != existing.category_id:
        target_cat = await faq_repo.get_category(conn, changes["category_id"])
        if target_cat is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Category not found",
            )

    target_slug = changes.get("slug", existing.slug)
    if target_slug != existing.slug or target_category_id != existing.category_id:
        dup = await faq_repo.get_article_by_category_and_slug(conn, target_category_id, target_slug)
        if dup is not None and dup.id != id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Slug already in use",
            )

    before_state = _article_to_audit_dict(existing)
    updated_art = await faq_repo.update_article(conn, id, changes)
    after_state = _article_to_audit_dict(updated_art)

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="faq_article.update",
        target_type="faq_article",
        target_id=id,
        before=before_state,
        after=after_state,
        reason=None,
    )
    return AdminArticleDetailResponse.model_validate(updated_art)


@router.delete("/articles/{id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_article(
    id: int,
    staff: StaffContext = Depends(require_web_staff("lead")),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    existing = await faq_repo.get_article(conn, id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Article not found",
        )

    before_state = _article_to_audit_dict(existing)
    await faq_repo.delete_article(conn, id)

    await audit_repo.record(
        conn,
        actor_user_id=staff.user.id,
        actor_kind="staff",
        action="faq_article.delete",
        target_type="faq_article",
        target_id=id,
        before=before_state,
        after=None,
        reason=None,
    )
