from __future__ import annotations

from pydantic import BaseModel


class DataFieldItem(BaseModel):
    name: str
    description: str | None
    type: str
    unit: str | None
    category: str


class DataCategoryItem(BaseModel):
    name: str
    fields: int
    regions: list[str]


class DataFieldsResponse(BaseModel):
    categories: list[DataCategoryItem]
    fields: list[DataFieldItem]
