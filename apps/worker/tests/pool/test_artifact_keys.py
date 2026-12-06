import pytest

from app.pool.artifact_keys import normalize_artifact_outputs
from app.pool.night import _resolve_alphas


def _art(outputs):
    return {"dag": {"nodes": [], "outputs": outputs}, "dependencies": {"fields": ["close"]}}


def test_rekeys_foreign_prefix_to_alpha_id():
    art = _art({"1.final": "node_a", "1.diff": "node_b"})
    out = normalize_artifact_outputs(art, "2")
    assert out["dag"]["outputs"] == {"2.final": "node_a", "2.diff": "node_b"}
    assert art["dag"]["outputs"] == {"1.final": "node_a", "1.diff": "node_b"}


test_rekeys_foreign_prefix_to_version_id = test_rekeys_foreign_prefix_to_alpha_id


def test_matching_prefix_is_unchanged():
    art = _art({"7.final": "node_a"})
    assert normalize_artifact_outputs(art, "7") is art


def test_mixed_prefixes_raise():
    with pytest.raises(ValueError):
        normalize_artifact_outputs(_art({"1.final": "a", "3.final": "b"}), "2")


def test_resolve_alphas_normalizes_outputs():
    alphas = {
        "2": {"artifact": _art({"1.final": "node_a"}), "settings": {}},
        "132": {"artifact": _art({"102.final": "node_b"}), "settings": {}},
    }
    _, _, artifacts = _resolve_alphas(alphas)
    assert artifacts["2"]["dag"]["outputs"] == {"2.final": "node_a"}
    assert artifacts["132"]["dag"]["outputs"] == {"132.final": "node_b"}
