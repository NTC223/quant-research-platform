from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from app.schemas.community import TopicResponse

SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower()
    return slug or "topic"


class AdminTopicResponse(TopicResponse):
    sort_order: int
    hidden_at: datetime | None = None


class AdminTopicListResponse(BaseModel):
    items: list[AdminTopicResponse]


class TopicCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    slug: str | None = Field(default=None, pattern=SLUG_PATTERN)
    description: str | None = None
    sort_order: int = 0


class TopicUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    slug: str | None = Field(default=None, pattern=SLUG_PATTERN)
    description: str | None = None
    sort_order: int | None = None

    @field_validator("name", "slug")
    @classmethod
    def check_not_null(cls, v: str | None, info: ValidationInfo) -> str | None:
        if v is None:
            raise ValueError(f"{info.field_name} cannot be null")
        return v
