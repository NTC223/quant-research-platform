from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, ValidationInfo, field_validator


class CategoryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    slug: str | None = Field(None, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    description: str | None = None
    parent_id: int | None = None
    sort_order: int = 0


class CategoryUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    slug: str | None = Field(None, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    description: str | None = None
    parent_id: int | None = None
    sort_order: int | None = None

    @field_validator("name", "slug")
    @classmethod
    def check_not_null(cls, v: str | None, info: ValidationInfo) -> str | None:
        if v is None:
            raise ValueError(f"{info.field_name} cannot be null")
        return v


class AdminCategoryResponse(BaseModel):
    id: int
    slug: str
    name: str
    description: str | None
    parent_id: int | None
    sort_order: int
    article_count: int
    child_count: int

    model_config = {"from_attributes": True}


class AdminCategoryListResponse(BaseModel):
    items: list[AdminCategoryResponse]


class ArticleCreate(BaseModel):
    category_id: int
    title: str = Field(..., min_length=1, max_length=255)
    slug: str | None = Field(None, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    body: str = Field(..., min_length=1)
    author_label: str | None = None
    read_minutes: int = Field(1, ge=1)
    is_promoted: bool = False
    sort_order: int = 0


class ArticleUpdate(BaseModel):
    category_id: int | None = None
    title: str | None = Field(None, min_length=1, max_length=255)
    slug: str | None = Field(None, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    body: str | None = Field(None, min_length=1)
    author_label: str | None = None
    read_minutes: int | None = Field(None, ge=1)
    is_promoted: bool | None = None
    sort_order: int | None = None

    @field_validator("title", "slug", "author_label")
    @classmethod
    def check_not_null(cls, v: str | None, info: ValidationInfo) -> str | None:
        if v is None:
            raise ValueError(f"{info.field_name} cannot be null")
        return v


class AdminArticleSummaryResponse(BaseModel):
    id: int
    category_id: int
    slug: str
    title: str
    is_promoted: bool
    sort_order: int
    updated_at: datetime

    model_config = {"from_attributes": True}


class AdminArticleListResponse(BaseModel):
    items: list[AdminArticleSummaryResponse]


class AdminArticleDetailResponse(BaseModel):
    id: int
    category_id: int
    slug: str
    title: str
    body: str
    author_label: str
    helpful_count: int
    total_feedback_count: int
    read_minutes: int
    published_at: datetime
    is_promoted: bool
    sort_order: int

    model_config = {"from_attributes": True}
