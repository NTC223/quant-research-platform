from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class SearchResultItem(BaseModel):
    result_type: Literal["article", "post"]
    id: int
    slug: str
    title: str
    snippet: str
    breadcrumb: str
    author_label: str
    created_at: datetime
    href: str

    model_config = {"from_attributes": True}


class SearchTypeCounts(BaseModel):
    all: int
    articles: int
    community: int


class SearchTopicCount(BaseModel):
    topic_id: int
    topic_slug: str
    name: str
    count: int


class SearchResponse(BaseModel):
    query: str
    type_counts: SearchTypeCounts
    topic_counts: list[SearchTopicCount]
    items: list[SearchResultItem]
    total: int
    page: int
    size: int
    pages: int
