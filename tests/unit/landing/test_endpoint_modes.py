import pytest

from pipelines.landing.config import resolve_endpoint

MODES_ENDPOINT = {
    "path": "/data/stocks",
    "enabled": True,
    "landing": {"format": "csv"},
    "modes": {
        "backfill": {"scope": "bulk_file", "params": {"years": 10}},
        "incremental": {
            "scope": "filtered_pages",
            "params": {"format": "csv", "limit": 10000},
            "window": {"param": "date.gte", "origin_column": "date", "settle_window_days": 10},
        },
    },
}


def test_resolve_endpoint_merges_the_selected_mode_onto_the_endpoint() -> None:
    resolved = resolve_endpoint(MODES_ENDPOINT, "incremental")

    assert resolved["scope"] == "filtered_pages"
    assert resolved["params"] == {"format": "csv", "limit": 10000}
    assert resolved["window"]["param"] == "date.gte"
    assert resolved["path"] == "/data/stocks"
    assert resolved["mode"] == "incremental"
    assert "modes" not in resolved


def test_resolve_endpoint_does_not_mutate_its_input() -> None:
    resolve_endpoint(MODES_ENDPOINT, "backfill")

    assert "scope" not in MODES_ENDPOINT
    assert set(MODES_ENDPOINT["modes"]) == {"backfill", "incremental"}


def test_endpoint_without_modes_is_returned_unchanged_for_incremental() -> None:
    plain = {"path": "/profile", "scope": "per_symbol", "params": {"symbol": "{symbol}"}}

    assert resolve_endpoint(plain, "incremental") is plain


def test_endpoint_without_modes_rejects_backfill() -> None:
    plain = {"path": "/profile", "scope": "per_symbol", "params": {}}

    with pytest.raises(ValueError, match="has no `modes`"):
        resolve_endpoint(plain, "backfill")


def test_scope_at_both_levels_is_an_error() -> None:
    broken = {**MODES_ENDPOINT, "scope": "reference"}

    with pytest.raises(ValueError, match="both"):
        resolve_endpoint(broken, "incremental")


def test_unknown_mode_is_an_error() -> None:
    with pytest.raises(ValueError, match="does not declare mode 'weekly'"):
        resolve_endpoint(MODES_ENDPOINT, "weekly")
