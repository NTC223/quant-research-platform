from app.schemas.alpha import AlphaResponse
import pytest

class FakeAlphaRow:
    id = 1
    name = "a"
    description = None
    owner_id = 7
    code = {"expr": "close"}
    raw_code = "close"
    is_valid = False
    status = "draft"
    tags = ["x"]
    created_at = updated_at = __import__("datetime").datetime(2026, 9, 2)
    metrics = None


def test_response_model_accepts_dataclass_not_orm():
    out = AlphaResponse.model_validate(FakeAlphaRow()).model_dump()
    assert out["owner_id"] == 7
    assert out["tags"] == ["x"]
    assert out["code"] == {"expr": "close"}


def test_response_model_rejects_mapping_only_object():
    with pytest.raises(Exception):
        AlphaResponse.model_validate({"just": "a dict without fields"})
