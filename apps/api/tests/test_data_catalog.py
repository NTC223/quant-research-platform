from fastapi.testclient import TestClient

from app.api.v1.endpoints.users import get_current_user
from app.deps.catalog import get_catalog
from app.main import app


def _client() -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: object()
    return TestClient(app)


def test_tat_ca_field_co_category_va_dem_khop():
    try:
        body = _client().get("/api/v1/data/fields").json()
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert len(body["fields"]) == len(get_catalog().names())
    assert {f["category"] for f in body["fields"]} <= {"Price Volume", "Fundamental", "Macro", "Group"}
    assert sum(c["fields"] for c in body["categories"]) == len(body["fields"])
    assert all(c["regions"] == ["USA"] for c in body["categories"])
    assert {f["type"] for f in body["fields"]} <= {"Matrix", "Group"}
