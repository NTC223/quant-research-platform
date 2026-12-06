from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.v1.endpoints.users import get_current_user
from app.deps.catalog import get_catalog
from app.schemas.data_catalog import DataCategoryItem, DataFieldItem, DataFieldsResponse

router = APIRouter()

REGIONS = ["USA"]

CATEGORY_BY_MART = {
    "curated_fields_price_daily": "Price Volume",
    "curated_fields_vwap_daily": "Price Volume",
    "curated_fields_rolling_daily": "Price Volume",
    "curated_fields_fundamental_daily": "Fundamental",
    "curated_fields_ratios_daily": "Fundamental",
    "curated_macro_daily": "Macro",
    "curated_fields_group_daily": "Group",
}
FALLBACK_CATEGORY = "Other"

TYPE_LABEL = {"NUMERIC_MATRIX": "Matrix", "GROUP_FIELD": "Group", "SCALAR": "Scalar", "CONFIG": "Config"}


@router.get("/fields", response_model=DataFieldsResponse)
async def list_data_fields(current_user=Depends(get_current_user)) -> DataFieldsResponse:
    fields = [
        DataFieldItem(
            name=spec.name,
            description=spec.description,
            type=TYPE_LABEL.get(spec.value_type.value, spec.value_type.value),
            unit=spec.unit,
            category=CATEGORY_BY_MART.get(spec.mart or "", FALLBACK_CATEGORY),
        )
        for spec in get_catalog().specs().values()
    ]
    fields.sort(key=lambda f: f.name)
    counts: dict[str, int] = {}
    for f in fields:
        counts[f.category] = counts.get(f.category, 0) + 1
    categories = [
        DataCategoryItem(name=name, fields=n, regions=REGIONS) for name, n in sorted(counts.items())
    ]
    return DataFieldsResponse(categories=categories, fields=fields)
