from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing_extensions import Self

RemovalReason = Literal[
    "spam",
    "harassment",
    "inappropriate",
    "private_info",
    "off_topic",
    "other",
]

REMOVAL_REASON_LABELS: dict[RemovalReason, str] = {
    "spam": "Spam",
    "harassment": "Harassment or abuse",
    "inappropriate": "Inappropriate content",
    "private_info": "Shares someone else's private information or alpha",
    "off_topic": "Off-topic or duplicate",
    "other": "Other",
}


class RemovalReasonItem(BaseModel):
    value: RemovalReason
    label: str


class RemovalRequest(BaseModel):
    reason: RemovalReason
    note: str | None = None

    @model_validator(mode="after")
    def validate_other_note(self) -> Self:
        if self.reason == "other":
            if not self.note or not self.note.strip():
                raise ValueError("Note is required when reason is 'other'")
        return self


class QueueItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: Literal["post", "comment"]
    id: int
    post_id: int
    post_title: str
    topic_id: int
    topic_name: str
    author_id: int
    author_username: str
    excerpt: str
    body: str
    pin_order: int | None = None
    created_at: datetime


class QueueResponse(BaseModel):
    items: list[QueueItemResponse]
    total: int
    page: int
    size: int
    pages: int


class RemovedItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: Literal["post", "comment"]
    id: int
    post_id: int
    post_title: str
    topic_id: int
    topic_name: str
    author_id: int
    author_username: str
    excerpt: str
    created_at: datetime
    body: str
    removed_by: int | None
    removed_by_username: str | None
    reason: RemovalReason
    note: str | None
    removed_at: datetime


class RemovedListResponse(BaseModel):
    items: list[RemovedItemResponse]
    total: int
    page: int
    size: int
    pages: int


class PinRequest(BaseModel):
    position: int | None = Field(default=None, ge=1, le=3)
