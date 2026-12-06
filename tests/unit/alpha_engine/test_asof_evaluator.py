from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from alpha_dsl import compile_alpha, load_catalog_dir
from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
from alpha_engine.asof_evaluator import evaluate_dag_asof
from alpha_engine.errors import EvaluationError
from alpha_engine.polars_evaluator import evaluate_artifact, evaluate_dag
from asof_oracle import oracle_eval

ROOT = Path(__file__).resolve().parents[3]
CATALOG = load_catalog_dir(ROOT / "configs" / "fields")

N_DAYS = 30
D0 = date(2024, 1, 1)
DAYS = [D0 + timedelta(days=i) for i in range(N_DAYS)]
TOL = 1e-9
SECURITIES = ("A", "B", "C", "D", "E")
FACTOR_COLS = (BASIS_PRICE_COL, BASIS_SPLIT_COL)
INDUSTRY = {"A": "tech", "B": "fin", "C": "tech", "D": "fin", "E": "tech"}
D_HOLES = (7, 22)

EVENTS = [
    {"security_id": "A", "date": DAYS[10], "split_f": 0.5, "div_f": 1.0},
    {"security_id": "A", "date": DAYS[20], "split_f": 1.0, "div_f": 0.98},
    {"security_id": "B", "date": DAYS[15], "split_f": 5.0, "div_f": 0.97},
    {"security_id": "D", "date": DAYS[12], "split_f": 0.25, "div_f": 1.0},
    {"security_id": "D", "date": DAYS[23], "split_f": 0.5, "div_f": 1.0},
]


def _has_bar(sec: str, i: int) -> bool:
    if sec == "C":
        return i >= 5
    if sec == "D":
        return i not in D_HOLES
    return True


def _close_of_day(sec: str, i: int) -> float | None:
    if not _has_bar(sec, i):
        return None
    if sec == "A":
        base = 100.0 + i + (0.0 if i <= 10 else ((i * 3) % 5) * 0.7)
        return base * (1.0 if i < 10 else 0.5 if i < 20 else 0.49)
    if sec == "B":
        base = 12.0 + 0.3 * i + ((i * 3) % 4) * 0.17
        return base * (1.0 if i < 15 else 5.0)
    if sec == "C":
        return 58.0 + ((i * 5) % 7) * 0.9 - 0.13 * i
    if sec == "D":
        base = 225.0 + 1.7 * i - ((i * 4) % 6) * 1.1
        return base * (1.0 if i < 12 else 0.25 if i < 23 else 0.125)
    return 61.3 - 0.4 * i + ((i * 2) % 5) * 0.8


def _volume_of_day(sec: str, i: int) -> float | None:
    if not _has_bar(sec, i):
        return None
    if sec == "A":
        return (1000.0 + 10.0 * ((i * 7) % 5)) * (1.0 if i < 10 else 2.0)
    if sec == "B":
        return (5000.0 + 50.0 * ((i * 3) % 7)) / (1.0 if i < 15 else 5.0)
    if sec == "C":
        return 800.0 + 20.0 * (i % 6)
    if sec == "D":
        return (3000.0 + 30.0 * ((i * 5) % 4)) * (1.0 if i < 12 else 4.0 if i < 23 else 8.0)
    return 1500.0 + 25.0 * (i % 5)


def _forward_factors() -> dict[tuple[str, date], tuple[float, float]]:
    out: dict[tuple[str, date], tuple[float, float]] = {}
    for sec in SECURITIES:
        g, gs = 1.0, 1.0
        for d in DAYS:
            for e in EVENTS:
                if e["security_id"] == sec and e["date"] == d:
                    g *= 1.0 / (e["split_f"] * e["div_f"])
                    gs *= 1.0 / e["split_f"]
            out[(sec, d)] = (g, gs)
    return out


def _build_tables() -> tuple[pl.DataFrame, pl.DataFrame]:
    factors = _forward_factors()
    rows = []
    for sec in SECURITIES:
        prev_hat: float | None = None
        for i, d in enumerate(DAYS):
            c = _close_of_day(sec, i)
            g, gs = factors[(sec, d)]
            hat = None if c is None else c * g
            ret = None if hat is None or prev_hat is None else hat / prev_hat - 1.0
            prev_hat = hat
            mul = (lambda k, c=c: None if c is None else c * k)
            rows.append({
                "date": d, "security_id": sec, "industry": INDUSTRY[sec],
                "open": mul(0.99 + 0.005 * (i % 4)), "high": mul(1.02), "low": mul(0.97), "close": c,
                "vwap": mul(1.005 if i % 3 else 0.995),
                "volume": _volume_of_day(sec, i), "returns": ret, "raw_close": c,
                BASIS_PRICE_COL: g if c is not None else None, BASIS_SPLIT_COL: gs if c is not None else None,
            })
    schema = {"date": pl.Date, "security_id": pl.String, "industry": pl.String,
              **{c: pl.Float64 for c in ("open", "high", "low", "close", "vwap", "volume", "returns", "raw_close",
                                         *FACTOR_COLS)}}
    engine = pl.DataFrame(rows, schema=schema).sort(["security_id", "date"])
    return engine.drop(*FACTOR_COLS), engine


RAW, ENGINE = _build_tables()


def _compile(expr: str) -> dict:
    return compile_alpha(expr, field_catalog=CATALOG).to_dict()


def _out_id(art: dict) -> str:
    return art["dag"]["outputs"]["alpha.final"]


def _values(frame: pl.DataFrame, col: str) -> pl.DataFrame:
    return frame.select("date", "security_id", pl.col(col).alias("value")).sort(["security_id", "date"])


def _engine_values(expr: str, frame: pl.DataFrame = ENGINE) -> pl.DataFrame:
    art = _compile(expr)
    return _values(evaluate_dag_asof(art["dag"], frame, art["basis"]), _out_id(art))


def _oracle_values(expr: str) -> pl.DataFrame:
    return oracle_eval(_compile(expr)["dag"], RAW, EVENTS)


def _plain_on_values_of_the_day(expr: str) -> pl.DataFrame:
    art = _compile(expr)
    return _values(evaluate_dag(art["dag"], RAW), _out_id(art))


def _cell(values: pl.DataFrame, sec: str, i: int) -> float | None:
    return values.filter((pl.col("security_id") == sec) & (pl.col("date") == DAYS[i]))["value"].item()


def _assert_same(got: pl.DataFrame, want: pl.DataFrame) -> None:
    joined = want.join(got, on=["security_id", "date"], how="full", suffix="_got", coalesce=True)
    assert joined.height == want.height == got.height
    bad_null = joined.filter(pl.col("value").is_null() != pl.col("value_got").is_null())
    assert bad_null.height == 0, f"null lệch vị trí:\n{bad_null}"
    bad = joined.filter((pl.col("value") - pl.col("value_got")).abs() > TOL)
    assert bad.height == 0, f"lệch quá {TOL}:\n{bad}"


def test_fixture_shape_and_no_knife_edge() -> None:
    assert RAW.height == ENGINE.height == len(SECURITIES) * N_DAYS
    converted = ENGINE.filter((pl.col(BASIS_PRICE_COL) != 1.0) | (pl.col(BASIS_SPLIT_COL) != 1.0)).select(
        "date", "security_id")
    for threshold in (60.0, 100.0):
        near = RAW.join(converted, on=["date", "security_id"]).filter((pl.col("close") - threshold).abs() < 1e-6)
        assert near.height == 0
    c_early = ENGINE.filter((pl.col("security_id") == "C") & (pl.col("date") < DAYS[5]))
    assert c_early["close"].null_count() == 5 and c_early[BASIS_PRICE_COL].null_count() == 5
    d_holes = ENGINE.filter((pl.col("security_id") == "D") & pl.col("date").is_in([DAYS[i] for i in D_HOLES]))
    for col in ("close", "volume", *FACTOR_COLS):
        assert d_holes[col].null_count() == 2
    differs = ENGINE.filter(pl.col(BASIS_PRICE_COL) != pl.col(BASIS_SPLIT_COL))["security_id"].unique().to_list()
    assert sorted(differs) == ["A", "B"]


def test_hand_close_of_a_on_day_9_seen_from_day_9_is_109() -> None:
    assert _cell(_engine_values("close"), "A", 9) == pytest.approx(109.0, abs=TOL)
    assert _cell(_oracle_values("close"), "A", 9) == pytest.approx(109.0, abs=TOL)


def test_hand_ts_delay_close_1_of_a_on_day_10_is_54_5() -> None:
    assert _cell(_engine_values("ts_delay(close, 1)"), "A", 10) == pytest.approx(54.5, abs=TOL)
    assert _cell(_oracle_values("ts_delay(close, 1)"), "A", 10) == pytest.approx(54.5, abs=TOL)


def test_hand_close_gt_100_of_a_is_1_on_day_9_and_0_on_day_10() -> None:
    got = _engine_values("close > 100")
    assert _cell(got, "A", 9) == 1.0
    assert _cell(got, "A", 10) == 0.0
    want = _oracle_values("close > 100")
    assert _cell(want, "A", 9) == 1.0
    assert _cell(want, "A", 10) == 0.0


def test_hand_ts_mean_close_2_of_a_on_day_10_is_54_75() -> None:
    assert _cell(_engine_values("ts_mean(close, 2)"), "A", 10) == pytest.approx(54.75, abs=TOL)
    assert _cell(_oracle_values("ts_mean(close, 2)"), "A", 10) == pytest.approx(54.75, abs=TOL)
    assert _cell(_engine_values("ts_delay(close, 1) > 60"), "A", 10) == 0.0


NON_STACK = ["close", "volume", "close * volume", "close - vwap", "close / open", "ts_mean(close, 5)", "ts_delta(close, 3) / close",
             "ts_rank(close, 5)", "ts_std_dev(volume, 5)", "rank(-returns)", "close > vwap", "close > 60", "close + 1", "log(close)",
             "rank(close)", "zscore(close * volume)", "if_else(returns > 0, close, open)", "power(close, 2)", "sqrt(close)",
             "ts_covariance(close, volume, 5)", "volume / ts_mean(volume, 5)", "raw_close", "2 + 3",
             "ts_mean(close, 5) > 100", "ts_delay(close, 1) > 60", "rank(close) * close", "if_else(close > 60, close, open)",
             "trade_when(close > 60, ts_mean(close, 5), -1)", "group_rank(close, industry)",
             "group_neutralize(close * volume, industry)", "power(close, 0.5) * sqrt(volume)"]


def _stateful_reference(expr: str) -> pl.DataFrame:
    art = _compile(expr)
    dag, out_id = art["dag"], _out_id(art)
    root = next(n for n in dag["nodes"] if n["id"] == out_id)
    by_id = {n["id"]: n for n in dag["nodes"]}
    inputs = [c for c in root["children"] if by_id[c].get("value_type") == "NUMERIC_MATRIX" and by_id[c]["kind"] != "literal"]
    frame = RAW
    for cid in inputs:
        col = oracle_eval({"nodes": dag["nodes"], "outputs": {"x": cid}}, RAW, EVENTS).rename({"value": cid})
        frame = frame.join(col, on=["date", "security_id"], how="left")
    frame = frame.sort(["security_id", "date"])
    return _values(evaluate_dag(dag, frame, precomputed=inputs), out_id)


REFERENCE = {"trade_when(close > 60, ts_mean(close, 5), -1)": _stateful_reference}


@pytest.mark.parametrize("expr", NON_STACK)
def test_matches_oracle(expr: str) -> None:
    want = REFERENCE[expr](expr) if expr in REFERENCE else _oracle_values(expr)
    _assert_same(_engine_values(expr), want)
    assert want["value"].null_count() < want.height


def test_stateful_reference_has_two_oracle_inputs() -> None:
    expr = "trade_when(close > 60, ts_mean(close, 5), -1)"
    art = _compile(expr)
    root = next(n for n in art["dag"]["nodes"] if n["id"] == _out_id(art))
    assert root["ref"] == "trade_when" and art["basis"][root["id"]]["rule"] == "stateful"
    kinds = [art["basis"][c]["cls"] for c in root["children"][:2]]
    assert kinds == ["GEN", "HOM"]
    plain = _plain_on_values_of_the_day(expr)
    ref = _stateful_reference(expr)
    assert plain.join(ref, on=["security_id", "date"]).filter(
        (pl.col("value") - pl.col("value_right")).abs() > TOL).height > 0


HOLES = ["ts_delay(close, 1)", "ts_mean(close, 5)", "ts_backfill(close, 3)", "ts_std_dev(volume, 5)",
         "ts_covariance(close, volume, 5)", "ts_decay_linear(close, 5, dense=false)", "ts_decay_linear(close, 5, dense=false) + 1",
         "rank(ts_decay_linear(close, 5, dense=false))", "ts_delay(close, 1) > 60", "rank(ts_mean(close, 5))"]


@pytest.mark.parametrize("expr", HOLES)
def test_matches_oracle_across_rows_without_a_bar(expr: str) -> None:
    want = _oracle_values(expr)
    _assert_same(_engine_values(expr), want)
    probe_days = [DAYS[i] for h in D_HOLES for i in (h, h + 1)]
    probe = want.filter(((pl.col("security_id") == "D") & pl.col("date").is_in(probe_days))
                        | ((pl.col("security_id") == "C") & (pl.col("date") < DAYS[5])))
    assert probe["value"].null_count() < probe.height


def test_hole_rows_get_the_factor_of_the_latest_earlier_bar() -> None:
    got = _engine_values("ts_delay(close, 1)")
    for hole in D_HOLES:
        assert _cell(got, "D", hole) == pytest.approx(_close_of_day("D", hole - 1), abs=TOL)
    close = _engine_values("close")
    assert [_cell(close, "D", h) for h in D_HOLES] == [None, None]


def test_factor_fill_direction_is_forward_then_backward() -> None:
    art = _compile("ts_delay(close, 1)")
    out = evaluate_dag_asof(art["dag"], ENGINE, art["basis"])
    factor = {(r["security_id"], r["date"]): (r[BASIS_PRICE_COL], r[BASIS_SPLIT_COL]) for r in out.iter_rows(named=True)}
    assert factor[("D", DAYS[21])] == (4.0, 4.0) and factor[("D", DAYS[23])] == (8.0, 8.0)
    assert factor[("D", DAYS[22])] == (4.0, 4.0)
    assert factor[("D", DAYS[7])] == (1.0, 1.0)
    assert all(factor[("C", DAYS[i])] == factor[("C", DAYS[5])] for i in range(5))
    got = _values(out, _out_id(art))
    assert _cell(got, "D", 22) == pytest.approx(_close_of_day("D", 21), abs=TOL)
    assert _cell(got, "D", 23) is None
    two_back = _engine_values("ts_delay(close, 2)")
    assert _cell(two_back, "D", 23) == pytest.approx(_close_of_day("D", 21) * 0.5, abs=TOL)
    assert _cell(_oracle_values("ts_delay(close, 2)"), "D", 23) == pytest.approx(_close_of_day("D", 21) * 0.5, abs=TOL)


@pytest.mark.parametrize("expr", ["rank(-returns)", "2 + 3"])
def test_all_inv_expression_is_bit_identical_to_plain_evaluator(expr: str) -> None:
    art = _compile(expr)
    assert {entry["cls"] for entry in art["basis"].values()} == {"INV"}
    out_id = _out_id(art)
    new = evaluate_dag_asof(art["dag"], ENGINE, art["basis"])
    old = evaluate_dag(art["dag"], ENGINE)
    assert new.columns == old.columns
    assert new[out_id].dtype == old[out_id].dtype
    assert new[out_id].to_list() == old[out_id].to_list()
    assert new.drop(*FACTOR_COLS).equals(old.drop(*FACTOR_COLS), null_equal=True)


def _round_price_tables() -> tuple[pl.DataFrame, pl.DataFrame, list[dict]]:
    spec = {
        "X98": (100.0, 1.0, 0.98),
        "X37": (100.0, 1.0 / 3.7, 1.0),
        "X03": (100.0, 0.3, 1.0),
        "Y99": (5.0, 1.0, 0.99),
        "Y7": (5.0, 7.0, 1.0),
    }
    days = DAYS[:4]
    events = [{"security_id": s, "date": days[1], "split_f": sf, "div_f": df} for s, (_, sf, df) in spec.items()]
    rows = []
    for s, (price, sf, df) in spec.items():
        g, gs = 1.0, 1.0
        for i, d in enumerate(days):
            if i == 1:
                g *= 1.0 / (sf * df)
                gs *= 1.0 / sf
            rows.append({"date": d, "security_id": s, "close": price, BASIS_PRICE_COL: g, BASIS_SPLIT_COL: gs})
    engine = pl.DataFrame(rows, schema={"date": pl.Date, "security_id": pl.String, "close": pl.Float64,
                                        BASIS_PRICE_COL: pl.Float64, BASIS_SPLIT_COL: pl.Float64}).sort(["security_id", "date"])
    return engine.drop(*FACTOR_COLS), engine, events


def test_round_price_fixture_really_breaks_multiply_then_divide() -> None:
    _, engine, _ = _round_price_tables()
    g = pl.col(BASIS_PRICE_COL)
    broken = engine.with_columns(rt=(pl.col("close") * g ** 1) * g ** -1).filter(pl.col("rt") != pl.col("close"))
    assert set(broken["close"].to_list()) == {100.0, 5.0}, broken


@pytest.mark.parametrize("expr,expected", [
    ("close >= 100", {100.0: 1.0, 5.0: 0.0}), ("close == 100", {100.0: 1.0, 5.0: 0.0}), ("close > 100", {100.0: 0.0, 5.0: 0.0}),
    ("close >= 5", {100.0: 1.0, 5.0: 1.0}), ("close == 5", {100.0: 0.0, 5.0: 1.0}), ("close < 5", {100.0: 0.0, 5.0: 0.0}),
    ("rank(close) * 0 + close == 100", {100.0: 1.0, 5.0: 0.0}),
])
def test_threshold_at_a_round_price_does_not_flip(expr: str, expected: dict[float, float]) -> None:
    raw, engine, events = _round_price_tables()
    art = _compile(expr)
    got = _values(evaluate_dag_asof(art["dag"], engine, art["basis"]), _out_id(art))
    price = raw.sort(["security_id", "date"])["close"].to_list()
    assert got["value"].to_list() == [expected[p] for p in price]
    assert got["value"].to_list() == oracle_eval(art["dag"], raw, events)["value"].to_list()


def test_bare_close_output_is_exactly_the_value_of_the_day() -> None:
    raw, engine, events = _round_price_tables()
    art = _compile("close")
    got = _values(evaluate_dag_asof(art["dag"], engine, art["basis"]), _out_id(art))
    assert got["value"].to_list() == raw.sort(["security_id", "date"])["close"].to_list()
    assert set(got["value"].to_list()) == {100.0, 5.0}
    main = _engine_values("close")
    assert main["value"].to_list() == RAW["close"].to_list()


@pytest.mark.parametrize("expr", ["trade_when(close > 60, close, -1)", "days_from_last_change(close > 60)",
                                  "ts_backfill(close > 60, 3)"])
def test_stateful_operator_uses_values_of_the_day(expr: str) -> None:
    art = _compile(expr)
    out_id = _out_id(art)
    assert art["basis"][out_id]["rule"] == "stateful"
    assert art["basis"][out_id]["cls"] == "INV"
    want = _plain_on_values_of_the_day(expr)
    _assert_same(_engine_values(expr), want)
    assert want["value"].n_unique() > 2


def test_group_backfill_on_basis_dependent_operand_goes_to_the_stack_path() -> None:
    expr = "group_backfill(close, industry, 5)"
    art = _compile(expr)
    entry = art["basis"][_out_id(art)]
    assert (entry["cls"], entry["rule"]) == ("GEN", "ts_expand")
    want = _oracle_values(expr)
    _assert_same(_engine_values(expr), want)
    assert [_cell(want, "D", h) is not None for h in D_HOLES] == [True, True]


def test_windowed_gen_node_with_a_non_ts_rule_is_refused() -> None:
    art = _compile("group_backfill(close, industry, 5)")
    out_id = _out_id(art)
    basis = {**art["basis"], out_id: {**art["basis"][out_id], "cls": "GEN", "rule": "xs"}}
    assert basis[out_id]["lb"] == 5
    with pytest.raises(EvaluationError, match="group_backfill"):
        evaluate_dag_asof(art["dag"], ENGINE, basis)
    art = _compile("rank(ts_mean(close, 5))")
    evaluate_dag_asof(art["dag"], ENGINE, art["basis"])


def _field_node_id(art: dict, ref: str) -> str:
    return next(n["id"] for n in art["dag"]["nodes"] if n["kind"] == "field" and n["ref"] == ref)


def test_artifact_compiled_with_real_catalog_passes_field_basis_check() -> None:
    art = _compile("close * volume / returns")
    out_id = _out_id(art)
    assert evaluate_artifact(art, ENGINE)[out_id].null_count() < ENGINE.height


def test_artifact_with_close_marked_inv_is_rejected() -> None:
    art = _compile("close > 60")
    close_id = _field_node_id(art, "close")
    art["basis"][close_id] = {**art["basis"][close_id], "cls": "INV", "p": 0, "q": 0}
    with pytest.raises(EvaluationError, match="close.*catalog field YAML"):
        evaluate_artifact(art, ENGINE)


def test_artifact_compiled_without_yaml_catalog_is_rejected() -> None:
    art = compile_alpha("close > 60").to_dict()
    assert art["basis"][_field_node_id(art, "close")]["cls"] == "INV"
    with pytest.raises(EvaluationError, match="close.*catalog field YAML"):
        evaluate_artifact(art, ENGINE)


def test_artifact_with_field_unknown_to_engine_catalog_is_rejected() -> None:
    art = _compile("close > 60")
    close_id = _field_node_id(art, "close")
    for node in art["dag"]["nodes"]:
        if node["id"] == close_id:
            node["ref"] = "no_such_field_xyz"
    frame = ENGINE.with_columns(pl.col("close").alias("no_such_field_xyz"))
    with pytest.raises(EvaluationError, match="no_such_field_xyz.*catalog field YAML"):
        evaluate_artifact(art, frame)


def test_evaluate_dag_asof_itself_does_not_check_field_basis() -> None:
    art = _compile("close > 60")
    close_id = _field_node_id(art, "close")
    basis = {**art["basis"], close_id: {**art["basis"][close_id], "cls": "INV", "p": 0, "q": 0}}
    evaluate_dag_asof(art["dag"], ENGINE, basis)


@pytest.mark.parametrize("missing", [BASIS_PRICE_COL, BASIS_SPLIT_COL])
def test_frame_without_factor_column_raises(missing: str) -> None:
    art = _compile("close")
    with pytest.raises(EvaluationError):
        evaluate_dag_asof(art["dag"], ENGINE.drop(missing), art["basis"])


def test_node_missing_from_basis_raises() -> None:
    art = _compile("close * volume")
    out_id = _out_id(art)
    basis = {k: v for k, v in art["basis"].items() if k != out_id}
    with pytest.raises(EvaluationError):
        evaluate_dag_asof(art["dag"], ENGINE, basis)


def test_node_id_equal_to_a_frame_column_is_refused() -> None:
    art = _compile("close > 60")
    close_id = _field_node_id(art, "close")
    rename = lambda nid: "close" if nid == close_id else nid
    dag = {"nodes": [{**n, "id": rename(n["id"]), "children": [rename(c) for c in n["children"]]} for n in art["dag"]["nodes"]],
           "outputs": art["dag"]["outputs"]}
    basis = {rename(k): v for k, v in art["basis"].items()}
    with pytest.raises(EvaluationError, match="close.*trùng"):
        evaluate_dag_asof(dag, ENGINE, basis)
    evaluate_dag_asof(art["dag"], ENGINE, art["basis"])


@pytest.mark.parametrize("internal", ["__last", "__row", "__g_tau", "__gs_tau", "__g_row", "__gs_row"])
def test_node_id_equal_to_an_internal_column_of_the_evaluator_is_refused(internal: str) -> None:
    art = _compile("ts_mean(close > 60, 5)")
    out_id = _out_id(art)
    rename = lambda nid: internal if nid == out_id else nid
    dag = {"nodes": [{**n, "id": rename(n["id"]), "children": [rename(c) for c in n["children"]]} for n in art["dag"]["nodes"]],
           "outputs": {k: rename(v) for k, v in art["dag"]["outputs"].items()}}
    basis = {rename(k): v for k, v in art["basis"].items()}
    with pytest.raises(EvaluationError, match="trùng"):
        evaluate_dag_asof(dag, ENGINE, basis)


def test_evaluate_artifact_routes_to_asof_evaluator() -> None:
    art = _compile("ts_delay(close, 1) > 60")
    out_id = _out_id(art)
    via_artifact = evaluate_artifact(art, ENGINE)
    direct = evaluate_dag_asof(art["dag"], ENGINE, art["basis"])
    assert via_artifact[out_id].to_list() == direct[out_id].to_list()
    assert via_artifact[out_id].to_list() != evaluate_dag(art["dag"], ENGINE)[out_id].to_list()


def test_evaluate_artifact_without_basis_raises() -> None:
    art = _compile("close")
    with pytest.raises(EvaluationError, match="artifact thiếu chú thích nền; biên dịch lại"):
        evaluate_artifact({"dag": art["dag"]}, ENGINE)


def test_precomputed_node_is_taken_from_the_frame_not_recomputed() -> None:
    art = _compile("rank(close) + 1")
    dag = art["dag"]
    out_id = dag["outputs"]["alpha.final"]
    rank_id = next(n["id"] for n in dag["nodes"] if n["kind"] == "call" and n["ref"] == "rank")
    frame = RAW.drop("close").with_columns(pl.lit(7.0).alias(rank_id))
    sub = {"nodes": [n for n in dag["nodes"] if n["kind"] != "field"], "outputs": dag["outputs"]}
    out = evaluate_dag(sub, frame, precomputed=[rank_id])
    assert out[out_id].to_list() == [8.0] * frame.height
