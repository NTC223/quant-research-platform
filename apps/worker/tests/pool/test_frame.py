import polars as pl
import pytest

from pathlib import Path

from alpha_dsl import compile_alpha, load_catalog_dir
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from app.pool.frame import final_output_keys, materialize_pool_frame


def _artifact(source: str, alpha_id: str) -> dict:
    return compile_alpha(
        source, alpha_id, field_catalog=load_catalog_dir(Path(__file__).resolve().parents[4] / "configs" / "fields")
    ).to_dict()


def _tall() -> pl.LazyFrame:
    return pl.LazyFrame({
        "date": ["2026-01-01"] * 3 + ["2026-01-02"] * 3,
        "security_id": ["A", "B", "C"] * 2,
        "close": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        "volume": [100.0, 200.0, 300.0, 400.0, 500.0, 600.0],
        BASIS_PRICE_COL: [1.0] * 6,
        BASIS_SPLIT_COL: [1.0] * 6,
    })


def test_selects_only_final_keys_not_every_intermediate_output():
    artifacts = {"a": _artifact("x = rank(close); x * 2", "a")}

    result = materialize_pool_frame(artifacts, _tall(), build_id="b1")

    value_cols = [c for c in result.frame.columns if c not in ("date", "security_id")]
    assert value_cols == ["a.final"]


def test_final_output_keys_ignores_intermediate_assignments():
    from alpha_dsl import DAG

    merged = DAG.from_dict(_artifact("x = rank(close); x * 2", "a")["dag"])
    assert final_output_keys(merged) == ["a.final"]


def test_dedup_ratio_is_positive_when_alphas_share_a_node():
    artifacts = {
        "a": _artifact("rank(close)", "a"),
        "b": _artifact("rank(close) * 2", "b"),
    }

    result = materialize_pool_frame(artifacts, _tall(), build_id="b1")

    assert result.dedup_ratio > 0.0


def test_dedup_ratio_is_zero_when_nothing_is_shared():
    artifacts = {
        "a": _artifact("close", "a"),
        "b": _artifact("volume", "b"),
    }

    result = materialize_pool_frame(artifacts, _tall(), build_id="b1")

    assert result.dedup_ratio == pytest.approx(0.0, abs=1e-9)


def test_cache_key_carries_operator_registry_version():
    from alpha_dsl import OPERATOR_REGISTRY_VERSION

    result = materialize_pool_frame({"a": _artifact("close", "a")}, _tall(), build_id="b1")

    assert result.cache_key_parts["operator_registry_version"] == OPERATOR_REGISTRY_VERSION
    assert result.cache_key_parts["data_build_id"] == "b1"
