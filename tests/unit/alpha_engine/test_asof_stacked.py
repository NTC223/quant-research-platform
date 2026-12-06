from __future__ import annotations

import polars as pl
import pytest

from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL, UNIVERSE_MASK_COLUMN, ResourceBudgetError
from alpha_engine import asof_evaluator
from alpha_engine.asof_evaluator import evaluate_dag_asof
from alpha_dsl.errors import SemanticError
from alpha_engine.errors import EvaluationError
from alpha_engine.polars_evaluator import evaluate_dag
from asof_oracle import oracle_eval
from test_asof_evaluator import (D_HOLES, DAYS, ENGINE, EVENTS, FACTOR_COLS, N_DAYS, RAW, SECURITIES, TOL, _assert_same, _cell,
                                 _compile, _engine_values, _oracle_values, _out_id, _plain_on_values_of_the_day, _values)

PRICE_COLS = ("open", "high", "low", "close", "vwap")

REGRESSION_NOW_HOM = [
    "ts_regression(close, open, 5)",
    "ts_regression(close, open, 5, lag=1)",
    "ts_regression(close, open, 5, lag=3)",
    "ts_regression(close, open, 5, lag=4)",
    "ts_regression(close, open, 3, lag=6, rettype=2)",
]

STACK = ["ts_mean(close > 60, 5)", "ts_sum(close > ts_mean(close, 3), 5)", "ts_mean(rank(close), 5)", "ts_rank(close + 1, 5)",
         "ts_delay(close > 60, 2)", "ts_mean(ts_delay(log(close), 2), 3)",
         "rank(ts_mean(close > 60, 5))", "ts_corr(rank(close), volume, 5)", "ts_mean(group_rank(close, industry), 4)",
         "ts_product(close, 3)", "kth_element(close, 5, 1)", "multiply(close, ts_delta(volume, 2), filter=true) > 0",
         "group_backfill(close, industry, 5)", "last_diff_value(close > 60, 3)", "ts_mean(close, 5) > ts_delay(close > 60, 1)",
         "ts_rank(ts_mean(close > 60, 3), 4)",
         "ts_std_dev(close > vwap, 4) + ts_delta(rank(volume), 3)",
         "ts_arg_max(close + 1, 12)", "ts_mean(group_backfill(close, industry, 3), 4)",
         "ts_regression(close > 60, open, 5, lag=3)",
         "ts_mean(ts_regression(log(close), open, 4, lag=3, rettype=3), 3)"]


def _block_root(art: dict) -> dict:
    roots = [n for n in art["dag"]["nodes"]
             if art["basis"][n["id"]]["cls"] == "GEN" and art["basis"][n["id"]]["rule"].startswith("ts_")]
    assert roots, "biểu thức không có node nào đi đường xếp chồng"
    return roots[-1]


def _window_rows(art: dict, root: dict) -> int:
    by_id = {n["id"]: n for n in art["dag"]["nodes"]}
    seen, todo, ts_nodes = set(), [root["id"]], 0
    while todo:
        nid = todo.pop()
        if nid in seen:
            continue
        seen.add(nid)
        ts_nodes += art["basis"][nid]["rule"].startswith("ts_")
        todo.extend(c for c in by_id[nid]["children"] if art["basis"][c]["cls"] == "GEN")
    return art["basis"][root["id"]]["lb"] + ts_nodes


def _engine_with(expr: str, frame: pl.DataFrame = ENGINE, **kwargs) -> pl.DataFrame:
    art = _compile(expr)
    return _values(evaluate_dag_asof(art["dag"], frame, art["basis"], **kwargs), _out_id(art))


NOT_STACKED = {"ts_sum(close > ts_mean(close, 3), 5)", "multiply(close, ts_delta(volume, 2), filter=true) > 0"}


def test_which_expressions_of_the_list_reach_the_stack_path() -> None:
    reached = set()
    for expr in STACK:
        art = _compile(expr)
        if any(e["cls"] == "GEN" and e["rule"].startswith("ts_") for e in art["basis"].values()):
            reached.add(expr)
    assert set(STACK) - reached == NOT_STACKED


@pytest.mark.parametrize("expr", STACK)
def test_stacked_matches_oracle(expr: str) -> None:
    want = _oracle_values(expr)
    _assert_same(_engine_values(expr), want)
    assert want["value"].null_count() < want.height


@pytest.mark.parametrize("expr", REGRESSION_NOW_HOM + [f"ts_regression(close, open, 5, rettype={r})" for r in range(10)])
def test_regression_homogeneous_matches_oracle(expr: str) -> None:
    want = _oracle_values(expr)
    _assert_same(_engine_values(expr), want)
    assert want["value"].null_count() < want.height


def test_regression_homogeneous_skips_stack(monkeypatch: pytest.MonkeyPatch) -> None:
    called = []

    def fail_if_called(*args, **kwargs):
        called.append(True)
        raise RuntimeError("_stacked_node should not be called for homogeneous regression")

    monkeypatch.setattr(asof_evaluator, "_stacked_node", fail_if_called)
    for expr in REGRESSION_NOW_HOM:
        _engine_values(expr)
    assert not called


def test_stacked_differs_from_values_of_the_day() -> None:
    for expr in ("ts_mean(close > 60, 5)", "ts_rank(close + 1, 5)", "ts_mean(rank(close), 5)"):
        plain = _plain_on_values_of_the_day(expr)
        want = _oracle_values(expr)
        diff = plain.join(want, on=["security_id", "date"]).filter((pl.col("value") - pl.col("value_right")).abs() > TOL)
        assert diff.height > 0, expr


def test_hand_ts_mean_of_close_gt_60_window_2_of_a_on_day_10_is_0() -> None:
    expr = "ts_mean(close > 60, 2)"
    assert _cell(_engine_values(expr), "A", 10) == 0.0
    assert _cell(_oracle_values(expr), "A", 10) == 0.0
    assert _cell(_plain_on_values_of_the_day(expr), "A", 10) == 0.5
    assert _cell(_engine_values(expr), "A", 9) == 1.0


def test_stacked_across_rows_without_a_bar() -> None:
    expr = "ts_mean(close > 60, 5)"
    want = _oracle_values(expr)
    got = _engine_values(expr)
    _assert_same(got, want)
    for hole in D_HOLES:
        assert _cell(want, "D", hole) is not None
        assert _cell(got, "D", hole) == pytest.approx(_cell(want, "D", hole), abs=TOL)
    assert _cell(got, "D", 22) == 1.0


def test_brief_expression_ts_mean_of_trade_when_is_plain_ts_mean_of_the_realised_column() -> None:
    inner, outer = "trade_when(close > 60, close, -1)", "ts_mean(trade_when(close > 60, close, -1), 3)"
    art = _compile(outer)
    assert art["basis"][_out_id(art)]["cls"] == "INV"
    realised = _engine_values(inner).rename({"value": "raw_close"})
    frame = RAW.drop("raw_close").join(realised, on=["date", "security_id"]).sort(["security_id", "date"])
    plain = _compile("ts_mean(raw_close, 3)")
    want = _values(evaluate_dag(plain["dag"], frame), _out_id(plain))
    _assert_same(_engine_values(outer), want)
    assert want["value"].n_unique() > 2


@pytest.mark.parametrize("template", ["ts_mean({} + close, 3)", "ts_rank({} - close, 4)", "ts_mean({} > close, 3)"])
def test_stateful_node_inside_a_stacked_block_is_a_leaf(template: str) -> None:
    inner = "trade_when(close > 60, close, -1)"
    expr = template.format(inner)
    art = _compile(expr)
    root = _block_root(art)
    stateful = [n for n in art["dag"]["nodes"] if art["basis"][n["id"]]["rule"] == "stateful"]
    assert len(stateful) == 1 and art["basis"][stateful[0]["id"]]["cls"] == "INV"
    assert art["basis"][root["id"]]["cls"] == "GEN"

    realised = _plain_on_values_of_the_day(inner).rename({"value": "raw_close"})
    raw = RAW.drop("raw_close").join(realised, on=["date", "security_id"]).sort(["security_id", "date"])
    reference = _compile(template.format("raw_close"))
    want = oracle_eval(reference["dag"], raw, EVENTS)
    _assert_same(_engine_values(expr), want)
    recomputed = _oracle_values(expr)
    diff = recomputed.join(want, on=["security_id", "date"]).filter(
        (pl.col("value") - pl.col("value_right")).abs() > TOL)
    assert diff.height > 0


@pytest.mark.parametrize("expr", ["ts_mean(close > 60, 5)", "ts_rank(ts_mean(close > 60, 3), 4)", "ts_delay(close > 60, 2)",
                                  "kth_element(close, 5, 1)", "last_diff_value(close > 60, 3)"])
def test_days_before_the_window_is_full_are_null_exactly_where_the_oracle_is_null(expr: str) -> None:
    art = _compile(expr)
    window = _window_rows(art, _block_root(art))
    early = pl.col("date") < DAYS[window]
    want, got = _oracle_values(expr).filter(early), _engine_values(expr).filter(early)
    assert want.height == window * len(SECURITIES)
    assert got["value"].is_null().to_list() == want["value"].is_null().to_list()
    _assert_same(got, want)


def test_warm_up_of_ts_mean_is_null_for_the_first_four_days() -> None:
    got = _engine_values("ts_mean(close > 60, 5)")
    assert [_cell(got, "A", i) for i in range(5)] == [None, None, None, None, 1.0]
    assert _cell(got, "C", 4) is None and _cell(got, "C", 5) is not None


def test_budget_too_small_for_one_basis_day_raises() -> None:
    art = _compile("ts_mean(close > 60, 5)")
    root = _block_root(art)
    with pytest.raises(ResourceBudgetError) as info:
        evaluate_dag_asof(art["dag"], ENGINE, art["basis"], max_stack_rows=10)
    assert isinstance(info.value, EvaluationError)
    message = str(info.value)
    assert root["id"] in message and "ts_mean" in message
    assert f"L = {_window_rows(art, root)}" in message and f"n = {len(SECURITIES)}" in message


def test_budget_error_is_raised_one_row_below_the_limit_and_not_at_it() -> None:
    art = _compile("ts_mean(close > 60, 5)")
    rows_per_day = len(SECURITIES) * (_window_rows(art, _block_root(art)) + 1)
    evaluate_dag_asof(art["dag"], ENGINE, art["basis"], max_stack_rows=rows_per_day)
    with pytest.raises(ResourceBudgetError):
        evaluate_dag_asof(art["dag"], ENGINE, art["basis"], max_stack_rows=rows_per_day - 1)


@pytest.mark.parametrize("expr", ["ts_mean(close > 60, 5)", "ts_rank(ts_mean(close > 60, 3), 4)", "ts_mean(rank(close), 5)",
                                  "group_backfill(close, industry, 5)", "ts_corr(rank(close), volume, 5)"])
@pytest.mark.parametrize("days_per_chunk", [1, 7])
def test_chunked_run_equals_the_default_run(expr: str, days_per_chunk: int) -> None:
    art = _compile(expr)
    rows_per_day = len(SECURITIES) * (_window_rows(art, _block_root(art)) + 1)
    assert N_DAYS % 7 != 0
    default = _engine_with(expr)
    chunked = _engine_with(expr, max_stack_rows=rows_per_day * days_per_chunk + (3 if days_per_chunk > 1 else 0))
    assert chunked["value"].to_list() == default["value"].to_list()
    _assert_same(chunked, _oracle_values(expr))


def test_chunk_plan_really_splits_the_days(monkeypatch: pytest.MonkeyPatch) -> None:
    art = _compile("ts_mean(close > 60, 5)")
    rows_per_day = len(SECURITIES) * (_window_rows(art, _block_root(art)) + 1)
    heights: list[int] = []
    real = asof_evaluator.evaluate_dag

    def spy(dag, frame, precomputed=()):
        heights.append(frame.height)
        return real(dag, frame, precomputed)

    monkeypatch.setattr(asof_evaluator, "evaluate_dag", spy)
    evaluate_dag_asof(art["dag"], ENGINE, art["basis"], max_stack_rows=rows_per_day * 7)
    assert len(heights) > 3 and max(heights) == rows_per_day * 7
    heights.clear()
    evaluate_dag_asof(art["dag"], ENGINE, art["basis"], max_stack_rows=rows_per_day)
    assert len(heights) == N_DAYS and max(heights) == rows_per_day


def test_shared_stacked_node_is_computed_once_and_both_parents_are_right(monkeypatch: pytest.MonkeyPatch) -> None:
    expr = "ts_mean(close > 60, 5) + rank(ts_mean(close > 60, 5)) * 2"
    art = _compile(expr)
    shared = [n for n in art["dag"]["nodes"] if n.get("ref") == "ts_mean"]
    assert len(shared) == 1
    parents = [n for n in art["dag"]["nodes"] if shared[0]["id"] in n["children"]]
    assert len(parents) == 2
    calls: list[str] = []
    real = asof_evaluator._stacked_node

    def spy(node, *args, **kwargs):
        calls.append(node["id"])
        return real(node, *args, **kwargs)

    monkeypatch.setattr(asof_evaluator, "_stacked_node", spy)
    got = _engine_values(expr)
    assert calls == [shared[0]["id"]]
    _assert_same(got, _oracle_values(expr))
    for parent in ("ts_mean(close > 60, 5) + 1", "rank(ts_mean(close > 60, 5))"):
        _assert_same(_engine_values(parent), _oracle_values(parent))


CUT = 20
LATE_EVENTS = [{"security_id": "C", "date": DAYS[24], "split_f": 0.5, "div_f": 1.0},
               {"security_id": "E", "date": DAYS[22], "split_f": 1.0, "div_f": 0.9},
               {"security_id": "A", "date": DAYS[27], "split_f": 3.0, "div_f": 0.95}]


def _changed_after_cut() -> pl.DataFrame:
    late = pl.col("date") > DAYS[CUT]
    frame = ENGINE.with_columns(
        [pl.when(late).then(pl.col(c) * 1.37 + 3.0).otherwise(pl.col(c)).alias(c) for c in (*PRICE_COLS, "raw_close")]
        + [pl.when(late).then(pl.col("volume") * 0.61 + 11.0).otherwise(pl.col("volume")).alias("volume"),
           pl.when(late).then(pl.col("returns") * -2.0 + 0.01).otherwise(pl.col("returns")).alias("returns")])
    for e in LATE_EVENTS:
        assert e["date"] > DAYS[CUT]
        hit = (pl.col("security_id") == e["security_id"]) & (pl.col("date") >= e["date"])
        frame = frame.with_columns(
            pl.when(hit).then(pl.col(BASIS_PRICE_COL) / (e["split_f"] * e["div_f"])).otherwise(pl.col(BASIS_PRICE_COL))
            .alias(BASIS_PRICE_COL),
            pl.when(hit).then(pl.col(BASIS_SPLIT_COL) / e["split_f"]).otherwise(pl.col(BASIS_SPLIT_COL))
            .alias(BASIS_SPLIT_COL))
    return frame


def test_changed_frame_keeps_every_row_up_to_the_cut() -> None:
    changed = _changed_after_cut()
    upto = pl.col("date") <= DAYS[CUT]
    assert changed.filter(upto).equals(ENGINE.filter(upto), null_equal=True)
    after = changed.filter(~upto).join(ENGINE.filter(~upto), on=["date", "security_id"], suffix="_old")
    for col in (*PRICE_COLS, "volume"):
        assert after.filter(pl.col(col).is_not_null() & (pl.col(col) == pl.col(f"{col}_old"))).height == 0
    assert after.filter(pl.col(BASIS_PRICE_COL) != pl.col(f"{BASIS_PRICE_COL}_old")).height > 0


@pytest.mark.parametrize("expr", ["ts_mean(close > 60, 5)", "ts_rank(ts_mean(close > 60, 3), 4)", "ts_corr(rank(close), volume, 5)",
                                  "group_backfill(close, industry, 5)",
                                  "ts_mean(close, 5)", "rank(close) * close", "trade_when(close > 60, ts_mean(close, 5), -1)"])
def test_no_look_ahead(expr: str) -> None:
    upto = pl.col("date") <= DAYS[CUT]
    before = _engine_with(expr)
    after = _engine_with(expr, _changed_after_cut())
    assert after.filter(upto)["value"].to_list() == before.filter(upto)["value"].to_list()
    assert before.filter(upto)["value"].null_count() < before.filter(upto).height
    assert after.filter(~upto)["value"].to_list() != before.filter(~upto)["value"].to_list()


ROUND_FACTORS = {"99": (1.0, 0.99), "7": (7.0, 1.0), "03": (0.3, 1.0)}
ROUND_PRICES = {"P": 5.0, "Q": 100.0}


def _round_tables() -> tuple[pl.DataFrame, pl.DataFrame, list[dict]]:
    days = DAYS[:6]
    rows, events = [], []
    for tag, price in ROUND_PRICES.items():
        for name, (sf, df) in ROUND_FACTORS.items():
            sec = f"{tag}{name}"
            events.append({"security_id": sec, "date": days[1], "split_f": sf, "div_f": df})
            for i, d in enumerate(days):
                g, gs = (1.0, 1.0) if i < 1 else (1.0 / (sf * df), 1.0 / sf)
                rows.append({"date": d, "security_id": sec, "close": price, BASIS_PRICE_COL: g, BASIS_SPLIT_COL: gs})
    engine = pl.DataFrame(rows, schema={"date": pl.Date, "security_id": pl.String, "close": pl.Float64,
                                        BASIS_PRICE_COL: pl.Float64, BASIS_SPLIT_COL: pl.Float64}).sort(["security_id", "date"])
    return engine.drop(*FACTOR_COLS), engine, events


def test_round_fixture_really_breaks_multiply_then_divide() -> None:
    _, engine, _ = _round_tables()
    g = pl.col(BASIS_PRICE_COL)
    broken = engine.with_columns(rt=(pl.col("close") * g ** 1) * g ** -1).filter(pl.col("rt") != pl.col("close"))
    assert set(broken["close"].to_list()) == {5.0, 100.0}, broken


@pytest.mark.parametrize("expr,expected", [
    ("ts_sum(close == 5, 1)", {5.0: 1.0, 100.0: 0.0}), ("ts_sum(close >= 5, 1)", {5.0: 1.0, 100.0: 1.0}),
    ("ts_sum(close > 5, 1)", {5.0: 0.0, 100.0: 1.0}), ("ts_mean(close == 100, 1)", {5.0: 0.0, 100.0: 1.0}),
    ("ts_sum(close >= 100, 1)", {5.0: 0.0, 100.0: 1.0}), ("ts_sum(close < 100, 1)", {5.0: 1.0, 100.0: 0.0}),
    ("ts_rank(close == 5, 1) * 0 + ts_sum(close <= 5, 1)", {5.0: 1.0, 100.0: 0.0}),
])
def test_threshold_at_a_round_price_is_exact_in_the_layer_of_the_basis_day(expr: str, expected: dict[float, float]) -> None:
    raw, engine, events = _round_tables()
    art = _compile(expr)
    _block_root(art)
    got = _values(evaluate_dag_asof(art["dag"], engine, art["basis"]), _out_id(art))
    price = raw.sort(["security_id", "date"])["close"].to_list()
    assert got["value"].to_list() == [expected[p] for p in price]
    assert got["value"].to_list() == oracle_eval(art["dag"], raw, events)["value"].to_list()


@pytest.mark.parametrize("expr", ["ts_sum(close == 5, 3)", "ts_mean(close >= 100, 4)", "ts_sum(close < 100, 2)",
                                  "ts_delay(close >= 5, 1)", "ts_sum(close == raw_close, 3)", "ts_rank(raw_close - close, 3)"])
def test_round_price_in_earlier_layers_matches_the_oracle_exactly(expr: str) -> None:
    raw, engine, events = _round_tables()
    raw = raw.with_columns(pl.col("close").alias("raw_close"))
    engine = engine.with_columns(pl.col("close").alias("raw_close"))
    art = _compile(expr)
    _block_root(art)
    got = _values(evaluate_dag_asof(art["dag"], engine, art["basis"]), _out_id(art))
    want = oracle_eval(art["dag"], raw, events)
    assert got["value"].to_list() == want["value"].to_list()
    assert want["value"].null_count() < want.height


def test_universe_mask_is_carried_into_the_stack() -> None:
    mask = [(i + 2 * j) % 4 != 0 for j in range(len(SECURITIES)) for i in range(N_DAYS)]
    raw = RAW.with_columns(pl.Series(UNIVERSE_MASK_COLUMN, mask))
    engine = ENGINE.with_columns(pl.Series(UNIVERSE_MASK_COLUMN, mask))
    for expr in ("ts_mean(pasteurize(close > 60), 3)", "ts_mean(rank(pasteurize(close)), 4)"):
        art = _compile(expr)
        _block_root(art)
        got = _values(evaluate_dag_asof(art["dag"], engine, art["basis"]), _out_id(art))
        want = oracle_eval(art["dag"], raw, EVENTS)
        _assert_same(got, want)
        assert got["value"].to_list() != _engine_values(expr.replace("pasteurize", ""))["value"].to_list()


def _hand_built_non_literal_window(expr: str, window: int = 5) -> dict:
    art = _compile(expr)
    dag, basis = art["dag"], art["basis"]
    win = next(n for n in dag["nodes"] if n["kind"] == "literal" and n["value"] == window and n["value_type"] == "SCALAR")
    left = {**win, "id": "hand_left", "key": "literal:2:SCALAR", "value": 2}
    right = {**win, "id": "hand_right", "key": "literal:3:SCALAR", "value": 3}
    patched = {**win, "key": "binary:+:SCALAR:hand", "kind": "binary", "ref": "+", "value": None,
               "children": ["hand_left", "hand_right"]}
    nodes = []
    for n in dag["nodes"]:
        if n["id"] == win["id"]:
            nodes += [left, right, patched]
        else:
            nodes.append(n)
    inv = {"cls": "INV", "p": 0, "q": 0, "lb": 0}
    basis = {**basis, "hand_left": {**inv, "rule": "literal"}, "hand_right": {**inv, "rule": "literal"},
             win["id"]: {**inv, "rule": "arith"}}
    for n in nodes:
        if win["id"] in n["children"]:
            basis[n["id"]] = {**basis[n["id"]], "lb": max(basis[c]["lb"] for c in n["children"])}
    return {**art, "dag": {**dag, "nodes": nodes}, "basis": basis}


def test_time_series_node_without_a_literal_window_is_refused_by_the_compiler() -> None:
    with pytest.raises(SemanticError, match="ts_mean.*'d'"):
        _compile("ts_mean(close > 60, 2 + 3)")


def test_time_series_node_without_a_literal_window_is_refused_by_the_engine_for_hand_built_dag() -> None:
    art = _hand_built_non_literal_window("ts_mean(close > 60, 5)")
    assert art["basis"][_out_id(art)]["lb"] == 0
    with pytest.raises(EvaluationError, match="ts_mean"):
        evaluate_dag_asof(art["dag"], ENGINE, art["basis"])


NON_LITERAL_LOOKBACK = ["ts_regression(close, open, 2 + 3, lag=3)", "ts_regression(close, open, 2+3, 3)"]
HAND_BUILT_LOOKBACK = ["ts_regression(close > 60, open, 5, lag=3)", "ts_regression(close > 60, open, 5, 3)"]
NON_LITERAL_LAG = ["ts_regression(close, open, 5, lag=1 + 2)", "ts_regression(close, open, 5, 1 + 2)"]


@pytest.mark.parametrize("expr", NON_LITERAL_LAG)
def test_non_literal_lag_never_reaches_the_engine_because_the_compiler_refuses_it(expr: str) -> None:
    with pytest.raises(SemanticError, match="lag"):
        _compile(expr)


@pytest.mark.parametrize("expr", NON_LITERAL_LOOKBACK)
def test_non_literal_lookback_parameter_of_ts_regression_is_refused_by_the_compiler(expr: str) -> None:
    with pytest.raises(SemanticError, match="ts_regression"):
        _compile(expr)


@pytest.mark.parametrize("expr", HAND_BUILT_LOOKBACK)
def test_non_literal_lookback_parameter_of_ts_regression_on_gen_operand_is_refused_by_the_engine(expr: str) -> None:
    art = _hand_built_non_literal_window(expr)
    assert any(art["basis"][n["id"]]["cls"] == "GEN" and art["basis"][n["id"]]["rule"].startswith("ts_")
               for n in art["dag"]["nodes"]), "thật sự đi đường xếp chồng: node GEN luật ts_*"
    assert art["basis"][_out_id(art)]["lb"] == 0
    with pytest.raises(EvaluationError, match="ts_regression"):
        evaluate_dag_asof(art["dag"], ENGINE, art["basis"])


@pytest.mark.parametrize("expr", ["ts_regression(close > 60, open, 5, lag=3)", "ts_regression(close > 60, open, 5, 3)"])
def test_literal_lag_of_ts_regression_matches_oracle_whether_keyword_or_positional(expr: str) -> None:
    art = _compile(expr)
    assert art["basis"][_block_root(art)["id"]]["lb"] == 8
    _assert_same(_engine_values(expr), _oracle_values(expr))


@pytest.mark.parametrize("expr", ["ts_mean(close, 2 + 3)", "ts_mean(returns, 2 + 3)", "ts_rank(close, 2 + 3)"])
def test_folded_constant_window_on_hom_or_inv_operand_is_refused_by_the_compiler(expr: str) -> None:
    with pytest.raises(SemanticError):
        _compile(expr)


def test_ts_delay_zero_on_gen_operand_is_refused() -> None:
    with pytest.raises(SemanticError, match="ts_delay"):
        _compile("ts_delay(close > 60, 0)")


@pytest.mark.parametrize("frame", [ENGINE.sort(["date", "security_id"]), ENGINE.filter(pl.col("date") != DAYS[3]).vstack(
    ENGINE.filter((pl.col("date") == DAYS[3]) & (pl.col("security_id") != "B"))).sort(["security_id", "date"])])
def test_frame_that_is_not_a_sorted_full_grid_is_refused(frame: pl.DataFrame) -> None:
    art = _compile("ts_mean(close > 60, 5)")
    with pytest.raises(EvaluationError, match="lưới"):
        evaluate_dag_asof(art["dag"], frame, art["basis"])


def test_output_frame_keeps_rows_columns_and_order() -> None:
    art = _compile("rank(ts_mean(close > 60, 5))")
    out = evaluate_dag_asof(art["dag"], ENGINE, art["basis"])
    assert out.height == ENGINE.height
    assert out.select("security_id", "date").equals(ENGINE.select("security_id", "date"))
    assert out.columns[:len(ENGINE.columns)] == ENGINE.columns
    assert not [c for c in out.columns if c.startswith("__") and c not in FACTOR_COLS]


@pytest.mark.parametrize("variable_form, literal_form", [
    ("d = 5; ts_mean(close > 60, d)", "ts_mean(close > 60, 5)"),
    ("d = 5; ts_av_diff(close, d)", "ts_av_diff(close, 5)"),
    ("a = 4; d = a; ts_rank(close + 1, d)", "ts_rank(close + 1, 4)"),
])
def test_variable_window_matches_oracle_and_literal_spelling_exactly(variable_form: str, literal_form: str) -> None:
    got = _engine_values(variable_form)
    assert got.equals(_engine_values(literal_form))
    art = _compile(variable_form)
    final_only = {**art["dag"], "outputs": {"alpha.final": _out_id(art)}}
    _assert_same(got, oracle_eval(final_only, RAW, EVENTS))
