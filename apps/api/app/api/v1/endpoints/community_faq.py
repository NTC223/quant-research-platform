import re

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, status

from app.api.v1.endpoints.users import get_current_user
from app.db import community_faq as faq_repo
from app.db.pool import get_conn
from app.db.users import UserRow as User
from app.schemas.community_faq import (
    HelpArticleCategoryRef,
    HelpArticleDetailResponse,
    HelpArticleSummary,
    HelpCategoryDetailResponse,
    HelpSectionResponse,
    HelpCategoryListResponse,
    HelpCategoryResponse,
    HelpPromotedArticle,
    HelpPromotedArticleListResponse,
)

router = APIRouter()


def _parse_id_prefix(slug: str) -> int:
    m = re.match(r"^(\d+)", slug)
    if not m:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return int(m.group(1))


@router.get("/categories", response_model=HelpCategoryListResponse)
async def list_categories(
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> HelpCategoryListResponse:
    rows = await faq_repo.list_categories(db)
    return HelpCategoryListResponse(items=[HelpCategoryResponse.model_validate(r) for r in rows])


@router.get("/categories/{category_slug}", response_model=HelpCategoryDetailResponse)
async def get_category(
    category_slug: str,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> HelpCategoryDetailResponse:
    category_id = _parse_id_prefix(category_slug)
    category = await faq_repo.get_category_by_slug(db, category_id)
    if category is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found")
    articles = await faq_repo.list_articles_by_category(db, category_id)
    parent = await faq_repo.get_category_by_slug(db, category.parent_id) if category.parent_id else None
    sections = []
    for child in await faq_repo.list_child_categories(db, category_id):
        child_articles = await faq_repo.list_articles_by_category(db, child.id)
        sections.append(
            HelpSectionResponse(
                id=child.id,
                slug=child.slug,
                name=child.name,
                articles=[HelpArticleSummary.model_validate(a) for a in child_articles],
            )
        )
    return HelpCategoryDetailResponse(
        id=category.id,
        slug=category.slug,
        name=category.name,
        description=category.description,
        parent=HelpArticleCategoryRef(id=parent.id, slug=parent.slug, name=parent.name) if parent else None,
        articles=[HelpArticleSummary.model_validate(a) for a in articles],
        sections=sections,
    )


@router.get("/articles/{article_slug}", response_model=HelpArticleDetailResponse)
async def get_article(
    article_slug: str,
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> HelpArticleDetailResponse:
    article_id = _parse_id_prefix(article_slug)
    article = await faq_repo.get_article(db, article_id)
    if article is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found")
    category = await faq_repo.get_category_by_slug(db, article.category_id)
    related = await faq_repo.list_related_articles(db, article.category_id, article.id)
    parent = await faq_repo.get_category_by_slug(db, category.parent_id) if category.parent_id else None
    return HelpArticleDetailResponse(
        id=article.id,
        slug=article.slug,
        title=article.title,
        body=article.body,
        author_label=article.author_label,
        read_minutes=article.read_minutes,
        published_at=article.published_at,
        helpful_count=article.helpful_count,
        total_feedback_count=article.total_feedback_count,
        category=HelpArticleCategoryRef(id=category.id, slug=category.slug, name=category.name),
        parent=HelpArticleCategoryRef(id=parent.id, slug=parent.slug, name=parent.name) if parent else None,
        related_articles=[HelpArticleSummary.model_validate(a) for a in related],
    )


@router.get("/promoted-articles", response_model=HelpPromotedArticleListResponse)
async def list_promoted_articles(
    db: asyncpg.Connection = Depends(get_conn),
    current_user: User = Depends(get_current_user),
) -> HelpPromotedArticleListResponse:
    rows = await faq_repo.list_promoted_articles(db)
    return HelpPromotedArticleListResponse(items=[HelpPromotedArticle(**r) for r in rows])
