from __future__ import annotations

from pathlib import Path
import tests
_repo_tests = str(Path(__file__).resolve().parents[2])
if _repo_tests not in getattr(tests, "__path__", []):
    tests.__path__.append(_repo_tests)

import polars as pl
import pytest

import alpha_engine.asof_evaluator as asof
from alpha_engine.asof_evaluator import evaluate_dag_asof, evaluate_dag_asof_partial
from alpha_engine.errors import EvaluationError, NodeEvaluationError, ResourceBudgetError
from alpha_engine.polars_operators import POLARS_OPERATORS

from test_asof_evaluator import ENGINE, _compile, _out_id

EXPR = "rank(ts_mean(close, 5) - ts_mean(close, 20))"


def _node_id(dag: dict, ref: str, window: int) -> str:
    by_id = {n["id"]: n for n in dag["nodes"]}
    for n in dag["nodes"]:
        if n.get("ref") != ref:
            continue
        if any(by_id[c].get("value") == window for c in n.get("children", [])):
            return n["id"]
    raise AssertionError(f"không thấy {ref}({window})")


def _explode(_series):
    raise ZeroDivisionError("nổ lúc collect")


def _patch_window_20(monkeypatch, replacement):
    real = POLARS_OPERATORS["ts_mean"]

    def patched(x, d):
        return replacement(real, x, d) if int(d) == 20 else real(x, d)

    monkeypatch.setitem(POLARS_OPERATORS, "ts_mean", patched)


def test_collect_error_reports_node_id(monkeypatch):
    art = _compile(EXPR)
    target = _node_id(art["dag"], "ts_mean", 20)
    _patch_window_20(monkeypatch, lambda real, x, d: real(x, d).map_batches(_explode, return_dtype=pl.Float64))

    with pytest.raises(NodeEvaluationError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    assert info.value.node_id == target
    assert info.value.op == "ts_mean"
    assert isinstance(info.value.__cause__, ZeroDivisionError)
    assert target in str(info.value) and "nổ lúc collect" in str(info.value)


def test_collect_error_with_release_reports_node_id(monkeypatch):
    art = _compile(EXPR)
    target = _node_id(art["dag"], "ts_mean", 20)
    _patch_window_20(monkeypatch, lambda real, x, d: real(x, d).map_batches(_explode, return_dtype=pl.Float64))

    with pytest.raises(NodeEvaluationError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], release=True, locate_failure=True)

    assert info.value.node_id == target


def test_build_error_reports_node_id(monkeypatch):
    art = _compile(EXPR)
    target = _node_id(art["dag"], "ts_mean", 20)

    def boom(_real, _x, _d):
        raise ValueError("nổ lúc dựng")

    _patch_window_20(monkeypatch, boom)

    with pytest.raises(NodeEvaluationError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    assert info.value.node_id == target
    assert isinstance(info.value.__cause__, ValueError)


def test_stacked_node_error_reports_node_id(monkeypatch):
    art = _compile("ts_mean(close > 5, 5)")
    target = _out_id(art)

    def boom(*_a, **_k):
        raise RuntimeError("nổ trong xếp chồng")

    monkeypatch.setattr(asof, "_stacked_node", boom)

    with pytest.raises(NodeEvaluationError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    assert info.value.node_id == target
    assert isinstance(info.value.__cause__, RuntimeError)


def test_intermediate_collect_error_blames_earlier_node(monkeypatch):
    art = _compile("ts_mean(ts_mean(close, 20) > 5, 5)")
    target = _node_id(art["dag"], "ts_mean", 20)
    _patch_window_20(monkeypatch, lambda real, x, d: real(x, d).map_batches(_explode, return_dtype=pl.Float64))

    with pytest.raises(NodeEvaluationError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    assert info.value.node_id == target


def test_bisect_cannot_reproduce_returns_none(monkeypatch):
    art = _compile(EXPR)
    calls = {"n": 0}
    real_collect = pl.LazyFrame.collect

    def flaky_collect(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ZeroDivisionError("chỉ nổ một lần")
        return real_collect(self, *a, **k)

    monkeypatch.setattr(pl.LazyFrame, "collect", flaky_collect)

    with pytest.raises(NodeEvaluationError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    assert info.value.node_id is None
    assert isinstance(info.value.__cause__, ZeroDivisionError)
    assert calls["n"] == 2


def test_bisect_other_error_returns_none(monkeypatch):
    art = _compile(EXPR)
    calls = {"n": 0}

    def collect(self, *a, **k):
        calls["n"] += 1
        raise (ZeroDivisionError("gốc") if calls["n"] == 1 else KeyError("khác"))

    monkeypatch.setattr(pl.LazyFrame, "collect", collect)

    with pytest.raises(NodeEvaluationError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    assert info.value.node_id is None
    assert isinstance(info.value.__cause__, ZeroDivisionError)


def test_bisect_is_logarithmic(monkeypatch):
    art = _compile(EXPR)
    _patch_window_20(monkeypatch, lambda real, x, d: real(x, d).map_batches(_explode, return_dtype=pl.Float64))
    calls = {"n": 0}
    real_collect = pl.LazyFrame.collect

    def counting(self, *a, **k):
        calls["n"] += 1
        return real_collect(self, *a, **k)

    monkeypatch.setattr(pl.LazyFrame, "collect", counting)

    with pytest.raises(NodeEvaluationError):
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    n_nodes = len(art["dag"]["nodes"])
    assert calls["n"] <= 2 + n_nodes.bit_length()


def test_bisect_deadline_returns_none(monkeypatch):
    art = _compile(EXPR)
    _patch_window_20(monkeypatch, lambda real, x, d: real(x, d).map_batches(_explode, return_dtype=pl.Float64))
    monkeypatch.setattr(asof, "_DIAGNOSE_DEADLINE_S", 0.0)

    with pytest.raises(NodeEvaluationError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    assert info.value.node_id is None


def test_memory_error_skips_bisect(monkeypatch):
    art = _compile(EXPR)
    calls = {"n": 0}

    def collect(self, *a, **k):
        calls["n"] += 1
        raise MemoryError("hết RAM")

    monkeypatch.setattr(pl.LazyFrame, "collect", collect)

    with pytest.raises(NodeEvaluationError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    assert info.value.node_id is None
    assert calls["n"] == 1


def test_resource_budget_error_keeps_type_and_carries_node_id(monkeypatch):
    art = _compile("ts_mean(close > 5, 5)")
    target = _out_id(art)

    def boom(*_a, **_k):
        raise ResourceBudgetError("vượt trần")

    monkeypatch.setattr(asof, "_stacked_node", boom)

    with pytest.raises(ResourceBudgetError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"], locate_failure=True)

    assert info.value.node_id == target


def test_success_path_unchanged():
    art = _compile(EXPR)
    full = evaluate_dag_asof(art["dag"], ENGINE, art["basis"])
    collected, kept = evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"])
    assert collected.equals(full)
    assert kept == {}


def test_is_evaluation_error():
    assert issubclass(NodeEvaluationError, EvaluationError)
    cause = ValueError("x")
    err = NodeEvaluationError("n1", "rank", cause)
    assert (err.node_id, err.op, err.cause) == ("n1", "rank", cause)
    assert "n1" in str(err) and "rank" in str(err) and "x" in str(err)


def test_default_collect_error_raises_original_cause_and_skips_bisect(monkeypatch):
    art = _compile(EXPR)
    _patch_window_20(monkeypatch, lambda real, x, d: real(x, d).map_batches(_explode, return_dtype=pl.Float64))

    def no_find(*_a, **_k):
        pytest.fail("_find_failing_node không được gọi khi locate_failure=False")

    monkeypatch.setattr(asof, "_find_failing_node", no_find)

    with pytest.raises(ZeroDivisionError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"])
    assert "nổ lúc collect" in str(info.value)


def test_default_build_error_raises_original_cause(monkeypatch):
    art = _compile(EXPR)

    def boom(_real, _x, _d):
        raise ValueError("nổ lúc dựng")

    _patch_window_20(monkeypatch, boom)

    with pytest.raises(ValueError) as info:
        evaluate_dag_asof_partial(art["dag"], ENGINE, art["basis"])
    assert "nổ lúc dựng" in str(info.value)


def test_evaluate_dag_asof_raises_original_cause_and_skips_bisect(monkeypatch):
    art = _compile(EXPR)
    _patch_window_20(monkeypatch, lambda real, x, d: real(x, d).map_batches(_explode, return_dtype=pl.Float64))

    def no_find(*_a, **_k):
        pytest.fail("_find_failing_node không được gọi trên evaluate_dag_asof")

    monkeypatch.setattr(asof, "_find_failing_node", no_find)

    with pytest.raises(ZeroDivisionError) as info:
        evaluate_dag_asof(art["dag"], ENGINE, art["basis"])
    assert "nổ lúc collect" in str(info.value)
