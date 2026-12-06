from datetime import datetime
from typing import Literal

from pydantic import BaseModel

Role = Literal["moderator", "lead"]


class AdminMeResponse(BaseModel):
    user_id: int
    username: str
    role: Role

    model_config = {"from_attributes": True}


class StaffTermResponse(BaseModel):
    id: int
    role: Role
    granted_by: int | None
    granted_by_username: str | None
    granted_at: datetime
    revoked_by: int | None
    revoked_by_username: str | None
    revoked_at: datetime | None

    model_config = {"from_attributes": True}


class StaffResponse(BaseModel):
    user_id: int
    username: str
    full_name: str | None
    email: str
    role: Role
    granted_by: int | None
    granted_by_username: str | None
    granted_at: datetime
    revoked_at: datetime | None
    revoked_by: int | None
    terms: list[StaffTermResponse] = []

    model_config = {"from_attributes": True}


class StaffListResponse(BaseModel):
    items: list[StaffResponse]


class CandidateResponse(BaseModel):
    user_id: int
    username: str
    email: str
    full_name: str | None
    active_role: Role | None

    model_config = {"from_attributes": True}


class CandidateListResponse(BaseModel):
    items: list[CandidateResponse]


class StaffGrant(BaseModel):
    user_id: int
