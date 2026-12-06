import copy
import sys
from pathlib import Path

import polars as pl
import pytest

from alpha_dsl import compile_alpha, load_catalog_dir
from alpha_engine.errors import EvaluationError
from alpha_engine.polars_evaluator import evaluate_artifact

from app.pool.frame import materialize_pool_frame

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tests" / "unit" / "alpha_engine"))
import test_asof_evaluator as asof  # noqa: E402

CATALOG = load_catalog_dir(ROOT / "configs" / "fields")


def _art(source: str, alpha_id: str) -> dict:
    return compile_alpha(source, alpha_id, field_catalog=CATALOG).to_dict()


def _single(art: dict, alpha_id: str) -> pl.DataFrame:
    out = evaluate_artifact(art, asof.ENGINE)
    col = art["dag"]["outputs"][f"{alpha_id}.final"]
    return out.select("date", "security_id", pl.col(col).alias("value"))


def _assert_same_as_single(pool: pl.DataFrame, art: dict, alpha_id: str) -> None:
    want = _single(art, alpha_id)
    got = pool.select("date", "security_id", pl.col(f"{alpha_id}.final").alias("value_got"))
    joined = want.join(got, on=["date", "security_id"], how="full", coalesce=True)
    assert joined.height == want.height == got.height == asof.ENGINE.height
    assert joined.filter(pl.col("value").is_null() != pl.col("value_got").is_null()).height == 0
    assert joined.filter((pl.col("value") - pl.col("value_got")).abs() > 1e-9).height == 0
    assert want["value"].null_count() < want.height


def _value(frame: pl.DataFrame, col: str, sec: str, i: int):
    return frame.filter((pl.col("security_id") == sec) & (pl.col("date") == asof.DAYS[i]))[col].item()


def test_pool_of_two_alphas_equals_each_alpha_alone():
    arts = {"a": _art("close > 60", "a"), "b": _art("rank(-returns)", "b")}
    pool = materialize_pool_frame(arts, asof.ENGINE.lazy(), build_id="b1").frame
    for alpha_id, art in arts.items():
        _assert_same_as_single(pool, art, alpha_id)
    assert _value(pool, "a.final", "A", 9) == 1.0
    assert _value(pool, "a.final", "A", 10) == 0.0


def test_pool_with_shared_subexpression_equals_each_alpha_alone():
    arts = {"a": _art("ts_mean(close, 5) > 100", "a"), "b": _art("rank(ts_mean(close, 5))", "b")}
    result = materialize_pool_frame(arts, asof.ENGINE.lazy(), build_id="b1")
    assert result.dedup_ratio > 0.0
    for alpha_id, art in arts.items():
        _assert_same_as_single(result.frame, art, alpha_id)


def test_basis_disagreement_on_shared_node_raises():
    a, b = _art("rank(close)", "a"), _art("rank(close) * 2", "b")
    shared = next(n for n in b["basis"] if n in a["basis"])
    b["basis"] = copy.deepcopy(b["basis"])
    b["basis"][shared]["p"] = b["basis"][shared]["p"] + 1
    with pytest.raises(EvaluationError, match=shared):
        materialize_pool_frame({"a": a, "b": b}, asof.ENGINE.lazy(), build_id="b1")


def test_artifact_without_basis_raises_like_evaluate_artifact():
    art = _art("close > 60", "a")
    del art["basis"]
    with pytest.raises(EvaluationError, match="thiếu chú thích nền"):
        materialize_pool_frame({"a": art}, asof.ENGINE.lazy(), build_id="b1")


def test_hom_output_shared_with_another_alpha_is_converted_to_value_of_the_day():
    arts = {"a": _art("ts_mean(close, 5)", "a"), "b": _art("ts_mean(close, 5) > 100", "b"),
            "c": _art("x = ts_mean(close, 5); x", "c")}
    pool = materialize_pool_frame(arts, asof.ENGINE.lazy(), build_id="b1").frame
    for alpha_id, art in arts.items():
        _assert_same_as_single(pool, art, alpha_id)
