from datetime import datetime

from pydantic import BaseModel


class HelpCategoryResponse(BaseModel):
    id: int
    slug: str
    name: str
    description: str | None
    article_count: int

    model_config = {"from_attributes": True}


class HelpCategoryListResponse(BaseModel):
    items: list[HelpCategoryResponse]


class HelpArticleSummary(BaseModel):
    id: int
    slug: str
    title: str

    model_config = {"from_attributes": True}


class HelpSectionResponse(BaseModel):
    id: int
    slug: str
    name: str
    articles: list[HelpArticleSummary]


class HelpArticleCategoryRef(BaseModel):
    id: int
    slug: str
    name: str


class HelpCategoryDetailResponse(BaseModel):
    id: int
    slug: str
    name: str
    description: str | None
    parent: HelpArticleCategoryRef | None = None
    articles: list[HelpArticleSummary]
    sections: list[HelpSectionResponse] = []


class HelpArticleDetailResponse(BaseModel):
    id: int
    slug: str
    title: str
    body: str
    author_label: str
    read_minutes: int
    published_at: datetime
    helpful_count: int
    total_feedback_count: int
    category: HelpArticleCategoryRef
    parent: HelpArticleCategoryRef | None = None
    related_articles: list[HelpArticleSummary]


class HelpPromotedArticle(BaseModel):
    id: int
    slug: str
    title: str
    category_slug: str


class HelpPromotedArticleListResponse(BaseModel):
    items: list[HelpPromotedArticle]
