from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

HelpType = Literal["question", "bug", "feature"]

Category = Literal[
    "IQC",
    "My Account",
    "Becoming a consultant",
    "Compensation",
    "Alphas / Super alphas",
    "BRAIN platform",
    "Competition",
    "Referral Program",
    "Genius Program",
    "Biometrics",
    "Training webinars",
    "Miscellaneous",
]

RequestStatus = Literal["open", "awaiting_reply", "solved"]


class AttachmentResponse(BaseModel):
    id: int
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime
    url: str

    model_config = {"from_attributes": True}


class RequestCommentResponse(BaseModel):
    id: int
    author_id: int
    author_username: str
    author_name: str
    is_staff: bool
    body: str
    created_at: datetime
    attachments: list[AttachmentResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class RequestSummary(BaseModel):
    id: int
    subject: str
    status: RequestStatus
    created_at: datetime
    last_activity_at: datetime

    model_config = {"from_attributes": True}


class RequestListResponse(BaseModel):
    items: list[RequestSummary]
    total: int
    page: int
    size: int
    pages: int


class RequestDetail(BaseModel):
    id: int
    subject: str
    description: str
    help_type: str
    category: str
    status: RequestStatus
    priority: str | None = None
    requester_id: int
    requester_username: str
    requester_name: str
    assignee_username: str | None = None
    created_at: datetime
    updated_at: datetime
    last_activity_at: datetime
    attachments: list[AttachmentResponse] = Field(default_factory=list)
    comments: list[RequestCommentResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class AdminRequestSummary(BaseModel):
    id: int
    subject: str
    status: RequestStatus
    help_type: str
    category: str
    requester_username: str
    assignee_username: str | None = None
    created_at: datetime
    last_activity_at: datetime

    model_config = {"from_attributes": True}


class AdminRequestListResponse(BaseModel):
    items: list[AdminRequestSummary]
    total: int
    page: int
    size: int
    pages: int
    counts: dict[str, int]


class AdminRequestStatusUpdate(BaseModel):
    status: RequestStatus
