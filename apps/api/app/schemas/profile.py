from __future__ import annotations

import datetime as dt
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.community_uploads import UPLOAD_NAME_RE

Gender = Literal["male", "female", "other", "prefer_not"]
PHOTO_URL_PREFIX = "/api/v1/community/uploads/"
PHONE_RE = re.compile(r"\+[1-9]\d{6,14}")
NAME_RE = re.compile(r"[^\W\d_]+(?: [^\W\d_]+)*")


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v


class BasicUpdate(_Section):
    first_name: str | None = Field(None, max_length=100)
    last_name: str | None = Field(None, max_length=100)
    legal_name: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, max_length=20)
    sms_consent: bool = False
    gender: Gender | None = None
    photo_url: str | None = Field(None, max_length=300)
    show_photo: bool = False
    show_name: bool = False

    @field_validator("first_name", "last_name", "legal_name")
    @classmethod
    def _name_is_letters_only(cls, v):
        if v is not None and not NAME_RE.fullmatch(v):
            raise ValueError("Name may contain only letters and spaces (no digits or special characters)")
        return v

    @field_validator("phone")
    @classmethod
    def _phone_is_e164(cls, v):
        if v is not None and not PHONE_RE.fullmatch(v):
            raise ValueError("Phone must be in international format, e.g. +84942364996")
        return v

    @field_validator("photo_url")
    @classmethod
    def _photo_must_be_our_upload(cls, v):
        if v is not None and not (
            v.startswith(PHOTO_URL_PREFIX) and UPLOAD_NAME_RE.fullmatch(v[len(PHOTO_URL_PREFIX):])
        ):
            raise ValueError("photo_url must be an image uploaded through the community uploads endpoint")
        return v


class LocationUpdate(_Section):
    country: str | None = Field(None, max_length=100)
    city: str | None = Field(None, max_length=100)


class EducationUpdate(_Section):
    university: str | None = Field(None, max_length=200)
    degree: str | None = Field(None, max_length=100)
    graduation_year: int | None = Field(None, ge=1950, le=2100)
    major: str | None = Field(None, max_length=200)
    gpa: float | None = Field(None, ge=0, le=99.99)
    max_gpa: float | None = Field(None, gt=0, le=99.99)
    is_stem: bool | None = None

    @model_validator(mode="after")
    def _gpa_within_max(self):
        if self.gpa is not None and self.max_gpa is not None and self.gpa > self.max_gpa:
            raise ValueError("gpa must not exceed max_gpa")
        return self


class EmploymentUpdate(_Section):
    is_employed: bool


class ProfileResponse(BaseModel):
    public_id: str
    username: str
    first_name: str | None
    last_name: str | None
    legal_name: str | None
    phone: str | None
    sms_consent: bool
    gender: Gender | None
    photo_url: str | None
    show_photo: bool
    show_name: bool
    country: str | None
    city: str | None
    university: str | None
    degree: str | None
    graduation_year: int | None
    major: str | None
    gpa: float | None
    max_gpa: float | None
    is_stem: bool | None
    is_employed: bool | None


class DayCount(BaseModel):
    date: dt.date
    count: int


class SummaryRow(BaseModel):
    key: Literal["displayed_period", "yesterday", "current_period",
                 "previous_period", "year_to_date", "total"]
    start: dt.date
    end: dt.date
    count: int


class PerformanceSeries(BaseModel):
    by_day: list[DayCount]
    summary: list[SummaryRow]


class PerformanceResponse(BaseModel):
    from_date: dt.date
    to_date: dt.date
    submitted: PerformanceSeries
    simulated: PerformanceSeries
