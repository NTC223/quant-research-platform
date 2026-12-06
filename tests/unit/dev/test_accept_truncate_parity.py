from __future__ import annotations

import math
from pathlib import Path
import pytest
import polars as pl

from alpha_dsl import compile_alpha, OperatorRegistry
from alpha_dsl.yaml_catalog import load_catalog_dir
from engine_parity.alphas import AlphaSpec, load_alphas, alphas_of_round, DEFAULT_SETTINGS
from engine_parity.results import AlphaResult

from scripts.dev.accept_truncate_parity import (
    AlphaData,
    CheckRow,
    compute_max_weight,
    is_untouched_non_industry,
    references_industry_field,
    check_pnl_match,
    evaluate_truncate_parity,
    format_table,
    load_eval_data,
    R21_06_MIN_CORR,
    R21_05_MIN_CORR,
    R21_05_MAX_WEIGHT_CENTER,
    R21_05_MAX_WEIGHT_TOL,
    R21_08_MIN_CORR,
    R21_08_MAX_WEIGHT_CENTER,
    R21_08_MAX_WEIGHT_TOL,
    R21_01_MIN_CORR,
    R21_02_MIN_CORR,
    R21_04_MIN_CORR,
    R21_04_MAX_SHARPE,
    R16_17_MIN_CORR,
    MAX_CORR_DROP,
    MAX_DAILY_PNL_DIFF_USD,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _make_orthogonal_vectors(n: int = 100) -> tuple[list[float], list[float]]:
    x = [float(i) for i in range(n)]
    mean_x = sum(x) / n
    u_raw = [val - mean_x for val in x]
    norm_u = math.sqrt(sum(val * val for val in u_raw))
    u = [val / norm_u for val in u_raw]

    y = [float(i * i) for i in range(n)]
    mean_y = sum(y) / n
    y_centered = [val - mean_y for val in y]
    proj = sum(yc * uc for yc, uc in zip(y_centered, u))
    v_raw = [yc - proj * uc for yc, uc in zip(y_centered, u)]
    norm_v = math.sqrt(sum(val * val for val in v_raw))
    v = [val / norm_v for val in v_raw]
    return u, v


def _make_paired_daily(target_corr: float, n: int = 100) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    u, v = _make_orthogonal_vectors(n)
    coef = math.sqrt(max(0.0, 1.0 - target_corr * target_corr))
    w = [target_corr * ui + coef * vi for ui, vi in zip(u, v)]

    dates = [f"2020-01-{i+1:02d}" if i < 31 else f"2020-02-{i-30:02d}" for i in range(n)]
    daily_x = [(d, round(ui * 1000.0, 6)) for d, ui in zip(dates, u)]
    daily_y = [(d, round(wi * 1000.0, 6)) for d, wi in zip(dates, w)]
    return daily_x, daily_y


def _make_alpha_result(
    alpha_id: str,
    side: str,
    daily: list[tuple[str, float]],
    sharpe: float = 1.0,
    window: list[str] | None = None,
) -> AlphaResult:
    return AlphaResult(
        alpha_id=alpha_id,
        side=side,
        daily=daily,
        yearly={2020: {"sharpe": sharpe, "pnl": 10000.0}},
        summary={"sharpe": sharpe, "pnl": 10000.0},
        provenance={"window": window or ["2020-01-01", "2020-12-31"]},
    )


def _make_weights_df(max_w: float) -> pl.DataFrame:
    return pl.DataFrame({
        "date": ["2020-01-01", "2020-01-01", "2020-01-02"],
        "security_id": [1, 2, 1],
        "w": [max_w, -max_w * 0.5, max_w * 0.8],
    })


def _create_passing_eval_data() -> dict[str, AlphaData]:
    specs = {
        "R21-06": AlphaSpec("R21-06", 21, "close", {"neutralization": "industry"}, "test"),
        "R21-05": AlphaSpec("R21-05", 21, "close > 100000 ? 100000 : rank(-returns)", {"neutralization": "market"}, "test"),
        "R21-08": AlphaSpec("R21-08", 21, "close", {"neutralization": "none"}, "test"),
        "R21-01": AlphaSpec("R21-01", 21, "ts_regression(ts_delay(close, 21), ts_step(1), 105, lag=0, rettype=2)", {"neutralization": "industry", "decay": 4}, "test"),
        "R21-02": AlphaSpec("R21-02", 21, "ts_regression(ts_delay(close, 21), ts_step(1), 105, lag=0, rettype=8)", {"neutralization": "industry", "decay": 4}, "test"),
        "R21-04": AlphaSpec("R21-04", 21, "diff = (open - ts_delay(close, 1)) / ts_delay(close, 1) - (close - open) / open; rank(ts_decay_linear(diff, 10))", {"neutralization": "industry", "decay": 30, "truncation": 0.02}, "test"),
        "R16-17": AlphaSpec("R16-17", 16, "rank(-ts_rank(returns, 60)) * rank(volume/adv20)", {"universe": "TOP1000", "neutralization": "industry", "decay": 60, "truncation": 0.01}, "test"),
        "R1-04": AlphaSpec("R1-04", 1, "rank(-returns)", {"neutralization": "market"}, "test"),
        "R1-01": AlphaSpec("R1-01", 1, "1", {"neutralization": "none", "truncation": 0.08}, "test"),
    }

    eval_data: dict[str, AlphaData] = {}

    d_ours, d_brain = _make_paired_daily(0.99)
    eval_data["R21-06"] = AlphaData(
        spec=specs["R21-06"],
        brain=_make_alpha_result("R21-06", "brain", d_brain),
        ours_after=_make_alpha_result("R21-06", "ours", d_ours),
    )

    d_ours, d_brain = _make_paired_daily(0.995)
    eval_data["R21-05"] = AlphaData(
        spec=specs["R21-05"],
        brain=_make_alpha_result("R21-05", "brain", d_brain),
        ours_after=_make_alpha_result("R21-05", "ours", d_ours),
        after_weights=_make_weights_df(10_000_000.0),
    )

    d_ours, d_brain = _make_paired_daily(0.999)
    eval_data["R21-08"] = AlphaData(
        spec=specs["R21-08"],
        brain=_make_alpha_result("R21-08", "brain", d_brain),
        ours_after=_make_alpha_result("R21-08", "ours", d_ours),
        after_weights=_make_weights_df(4_500_000.0),
    )

    d_ours, d_brain = _make_paired_daily(0.95)
    eval_data["R21-01"] = AlphaData(
        spec=specs["R21-01"],
        brain=_make_alpha_result("R21-01", "brain", d_brain),
        ours_after=_make_alpha_result("R21-01", "ours", d_ours),
    )

    d_ours, d_brain = _make_paired_daily(0.93)
    eval_data["R21-02"] = AlphaData(
        spec=specs["R21-02"],
        brain=_make_alpha_result("R21-02", "brain", d_brain),
        ours_after=_make_alpha_result("R21-02", "ours", d_ours),
    )

    d_ours, d_brain = _make_paired_daily(0.97)
    eval_data["R21-04"] = AlphaData(
        spec=specs["R21-04"],
        brain=_make_alpha_result("R21-04", "brain", d_brain),
        ours_after=_make_alpha_result("R21-04", "ours", d_ours, sharpe=0.99),
    )

    d_ours, d_brain = _make_paired_daily(0.85)
    eval_data["R16-17"] = AlphaData(
        spec=specs["R16-17"],
        brain=_make_alpha_result("R16-17", "brain", d_brain),
        ours_after=_make_alpha_result("R16-17", "ours", d_ours),
    )

    d_brain, db_ours = _make_paired_daily(0.92)
    _, da_ours = _make_paired_daily(0.915)
    eval_data["R1-04"] = AlphaData(
        spec=specs["R1-04"],
        brain=_make_alpha_result("R1-04", "brain", d_brain),
        ours_before=_make_alpha_result("R1-04", "ours", db_ours),
        ours_after=_make_alpha_result("R1-04", "ours", da_ours),
    )

    daily_fixed = [("2020-01-01", 100.0), ("2020-01-02", 200.0)]
    eval_data["R1-01"] = AlphaData(
        spec=specs["R1-01"],
        brain=_make_alpha_result("R1-01", "brain", daily_fixed),
        ours_before=_make_alpha_result("R1-01", "ours", daily_fixed),
        ours_after=_make_alpha_result("R1-01", "ours", daily_fixed),
        before_weights=_make_weights_df(500_000.0),
    )

    return eval_data


def test_evaluate_truncate_parity_all_pass():
    eval_data = _create_passing_eval_data()
    rows = evaluate_truncate_parity(eval_data)
    assert len(rows) == 9
    for r in rows:
        assert r.status == "ĐẠT", f"{r.id} trượt: {r.value} (ngưỡng {r.threshold})"

    tbl = format_table(rows)
    assert "| id | Giá trị | Ngưỡng | Kết luận |" in tbl
    assert "ĐẠT" in tbl
    assert "TRƯỢT" not in tbl


def test_evaluate_truncate_parity_failures_each_threshold():
    data = _create_passing_eval_data()
    d_ours, d_brain = _make_paired_daily(0.97)
    data["R21-06"].ours_after = _make_alpha_result("R21-06", "ours", d_ours)
    data["R21-06"].brain = _make_alpha_result("R21-06", "brain", d_brain)
    rows = evaluate_truncate_parity(data)
    assert rows[0].id == "HAR 60 close (R21-06)"
    assert rows[0].status == "TRƯỢT"

    data = _create_passing_eval_data()
    d_ours, d_brain = _make_paired_daily(0.985)
    data["R21-05"].ours_after = _make_alpha_result("R21-05", "ours", d_ours)
    data["R21-05"].brain = _make_alpha_result("R21-05", "brain", d_brain)
    rows = evaluate_truncate_parity(data)
    assert rows[1].id == "HAR 59 (R21-05)"
    assert rows[1].status == "TRƯỢT"

    data = _create_passing_eval_data()
    data["R21-05"].after_weights = _make_weights_df(10_400_000.0)
    rows = evaluate_truncate_parity(data)
    assert rows[1].id == "HAR 59 (R21-05)"
    assert rows[1].status == "TRƯỢT"

    data = _create_passing_eval_data()
    d_ours, d_brain = _make_paired_daily(0.995)
    data["R21-08"].ours_after = _make_alpha_result("R21-08", "ours", d_ours)
    data["R21-08"].brain = _make_alpha_result("R21-08", "brain", d_brain)
    rows = evaluate_truncate_parity(data)
    assert rows[2].id == "HAR 62 (R21-08)"
    assert rows[2].status == "TRƯỢT"

    data = _create_passing_eval_data()
    data["R21-08"].after_weights = _make_weights_df(4_800_000.0)
    rows = evaluate_truncate_parity(data)
    assert rows[2].id == "HAR 62 (R21-08)"
    assert rows[2].status == "TRƯỢT"

    data = _create_passing_eval_data()
    d_ours, d_brain = _make_paired_daily(0.93)
    data["R21-01"].ours_after = _make_alpha_result("R21-01", "ours", d_ours)
    data["R21-01"].brain = _make_alpha_result("R21-01", "brain", d_brain)
    rows = evaluate_truncate_parity(data)
    assert rows[3].id == "A (R21-01)"
    assert rows[3].status == "TRƯỢT"

    data = _create_passing_eval_data()
    d_ours, d_brain = _make_paired_daily(0.91)
    data["R21-02"].ours_after = _make_alpha_result("R21-02", "ours", d_ours)
    data["R21-02"].brain = _make_alpha_result("R21-02", "brain", d_brain)
    rows = evaluate_truncate_parity(data)
    assert rows[4].id == "B (R21-02)"
    assert rows[4].status == "TRƯỢT"

    data = _create_passing_eval_data()
    d_ours, d_brain = _make_paired_daily(0.95)
    data["R21-04"].ours_after = _make_alpha_result("R21-04", "ours", d_ours, sharpe=0.99)
    data["R21-04"].brain = _make_alpha_result("R21-04", "brain", d_brain)
    rows = evaluate_truncate_parity(data)
    assert rows[5].id == "D (R21-04)"
    assert rows[5].status == "TRƯỢT"

    data = _create_passing_eval_data()
    d_ours, d_brain = _make_paired_daily(0.97)
    data["R21-04"].ours_after = _make_alpha_result("R21-04", "ours", d_ours, sharpe=1.10)
    data["R21-04"].brain = _make_alpha_result("R21-04", "brain", d_brain)
    rows = evaluate_truncate_parity(data)
    assert rows[5].id == "D (R21-04)"
    assert rows[5].status == "TRƯỢT"

    data = _create_passing_eval_data()
    d_ours, d_brain = _make_paired_daily(0.83)
    data["R16-17"].ours_after = _make_alpha_result("R16-17", "ours", d_ours)
    data["R16-17"].brain = _make_alpha_result("R16-17", "brain", d_brain)
    rows = evaluate_truncate_parity(data)
    assert rows[6].id == "R16-17"
    assert rows[6].status == "TRƯỢT"

    data = _create_passing_eval_data()
    d_brain, db_ours = _make_paired_daily(0.95)
    _, da_ours = _make_paired_daily(0.91)
    data["R1-04"].ours_before = _make_alpha_result("R1-04", "ours", db_ours)
    data["R1-04"].ours_after = _make_alpha_result("R1-04", "ours", da_ours)
    data["R1-04"].brain = _make_alpha_result("R1-04", "brain", d_brain)
    rows = evaluate_truncate_parity(data)
    assert rows[7].id == "alphas.yaml (corr drop)"
    assert rows[7].status == "TRƯỢT"
    assert "R1-04" in rows[7].explanation

    data = _create_passing_eval_data()
    daily_b = [("2020-01-01", 100.0), ("2020-01-02", 200.0)]
    daily_a = [("2020-01-01", 100.0), ("2020-01-02", 202.5)]
    data["R1-01"].ours_before = _make_alpha_result("R1-01", "ours", daily_b)
    data["R1-01"].ours_after = _make_alpha_result("R1-01", "ours", daily_a)
    rows = evaluate_truncate_parity(data)
    assert rows[8].id == "untouched non-industry (PnL)"
    assert rows[8].status == "TRƯỢT"
    assert "R1-01" in rows[8].explanation


def test_evaluate_truncate_parity_missing_results():
    data = _create_passing_eval_data()

    data["R21-06"].brain = None
    rows = evaluate_truncate_parity(data)
    assert rows[0].id == "HAR 60 close (R21-06)"
    assert rows[0].status == "TRƯỢT"
    assert "thiếu" in rows[0].value

    data = _create_passing_eval_data()
    data["R21-05"].after_weights = None
    rows = evaluate_truncate_parity(data)
    assert rows[1].id == "HAR 59 (R21-05)"
    assert rows[1].status == "TRƯỢT"

    data = _create_passing_eval_data()
    data["R16-17"].ours_after = None
    rows = evaluate_truncate_parity(data)
    assert rows[6].id == "R16-17"
    assert rows[6].status == "TRƯỢT"
    assert "thiếu" in rows[6].value

    data = _create_passing_eval_data()
    del data["R21-01"]
    rows = evaluate_truncate_parity(data)
    assert rows[3].id == "A (R21-01)"
    assert rows[3].status == "TRƯỢT"
    assert "thiếu" in rows[3].value

    data = _create_passing_eval_data()
    data["R21-02"].ours_after = None
    rows = evaluate_truncate_parity(data)
    assert rows[4].id == "B (R21-02)"
    assert rows[4].status == "TRƯỢT"

    data = _create_passing_eval_data()
    data["R21-04"].ours_after = None
    rows = evaluate_truncate_parity(data)
    assert rows[5].id == "D (R21-04)"
    assert rows[5].status == "TRƯỢT"

    data = _create_passing_eval_data()
    data["R21-08"].ours_after = None
    rows = evaluate_truncate_parity(data)
    assert rows[2].id == "HAR 62 (R21-08)"
    assert rows[2].status == "TRƯỢT"

    data = _create_passing_eval_data()
    data["R21-08"].after_weights = None
    rows = evaluate_truncate_parity(data)
    assert rows[2].id == "HAR 62 (R21-08)"
    assert rows[2].status == "TRƯỢT"

    data = _create_passing_eval_data()
    data["R1-04"].ours_after = None
    rows = evaluate_truncate_parity(data)
    assert rows[7].id == "alphas.yaml (corr drop)"
    assert rows[7].status == "TRƯỢT"
    assert "R1-04" in rows[7].explanation

    data = _create_passing_eval_data()
    data["R1-01"].ours_after = None
    rows = evaluate_truncate_parity(data)
    assert rows[8].id == "untouched non-industry (PnL)"
    assert rows[8].status == "TRƯỢT"
    assert "R1-01" in rows[8].explanation


def test_load_eval_data_and_main_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from engine_parity.results import write_result
    from scripts.dev.accept_truncate_parity import main

    runs_root = tmp_path / "runs"
    runs_root.mkdir()

    round_21_dir = runs_root / "round-21"
    round_16_dir = runs_root / "round-16"
    round_21_dir.mkdir()
    round_16_dir.mkdir()

    eval_data = _create_passing_eval_data()

    for aid, adata in eval_data.items():
        if adata.spec.round == 21:
            r_dir = round_21_dir
        elif aid == "R16-17":
            r_dir = round_16_dir
        else:
            r_dir = runs_root / f"round-{adata.spec.round}"

        if adata.brain:
            write_result(r_dir, adata.brain)
        if adata.ours_before:
            out = write_result(r_dir / "before", adata.ours_before)
            if adata.before_weights is not None:
                adata.before_weights.write_parquet(out / "weights.parquet")
        if adata.ours_after:
            out = write_result(r_dir / "after", adata.ours_after)
            if adata.after_weights is not None:
                adata.after_weights.write_parquet(out / "weights.parquet")

    mock_yaml_path = tmp_path / "mock_alphas.yaml"
    import yaml
    mock_data = {
        "alphas": [
            {
                "id": a.spec.id,
                "round": a.spec.round,
                "expression": a.spec.expression,
                "settings": {k: v for k, v in a.spec.settings.items() if k in DEFAULT_SETTINGS and v != DEFAULT_SETTINGS[k]},
                "isolates": a.spec.isolates,
            }
            for a in eval_data.values()
        ]
    }
    with open(mock_yaml_path, "w", encoding="utf-8") as f:
        yaml.dump(mock_data, f)

    loaded = load_eval_data(
        results_dir=round_21_dir,
        before_label="before",
        after_label="after",
        alphas_path=mock_yaml_path,
    )
    assert "R21-06" in loaded
    assert loaded["R21-06"].brain is not None
    assert loaded["R21-06"].ours_after is not None

    rows = evaluate_truncate_parity(loaded)
    for r in rows:
        assert r.status == "ĐẠT", f"{r.id} trượt: {r.value}"

    monkeypatch.setattr(
        "sys.argv",
        [
            "accept_truncate_parity.py",
            "--results",
            str(round_21_dir),
            "--before-label",
            "before",
            "--after-label",
            "after",
            "--alphas",
            str(mock_yaml_path),
        ],
    )
    exit_code = main()
    assert exit_code == 0

    empty_round = tmp_path / "empty-round-21"
    empty_round.mkdir()
    monkeypatch.setattr(
        "sys.argv",
        [
            "accept_truncate_parity.py",
            "--results",
            str(empty_round),
            "--before-label",
            "before",
            "--after-label",
            "after",
            "--alphas",
            str(mock_yaml_path),
        ],
    )
    exit_code_fail = main()
    assert exit_code_fail == 1


def test_helper_functions():
    assert compute_max_weight(None) is None
    assert compute_max_weight(pl.DataFrame()) is None
    df_w = pl.DataFrame({"w": [1_000_000.0, -2_000_000.0]})
    assert compute_max_weight(df_w, book_size=20_000_000.0) == pytest.approx(0.10)

    spec_ind = AlphaSpec("x", 1, "c", {"neutralization": "industry"}, "")
    assert not is_untouched_non_industry(spec_ind, df_w)

    spec_none = AlphaSpec("x", 1, "c", {"neutralization": "none", "truncation": 0.08, "book_size": 20_000_000.0}, "")
    assert not is_untouched_non_industry(spec_none, df_w)
    df_w2 = pl.DataFrame({"w": [1_000_000.0, -1_000_000.0]})
    assert is_untouched_non_industry(spec_none, df_w2)

    spec_zero_trunc = AlphaSpec("x", 1, "c", {"neutralization": "market", "truncation": 0.0}, "")
    assert is_untouched_non_industry(spec_zero_trunc, None)

    d1 = [("2020-01-01", 10.0), ("2020-01-02", 20.0)]
    d2 = [("2020-01-01", 10.5), ("2020-01-02", 20.2)]
    ok, diff = check_pnl_match(d1, d2, max_allowed_diff=1.0)
    assert ok is True
    assert diff == pytest.approx(0.5)

    d3 = [("2020-01-01", 10.0), ("2020-01-02", 21.5)]
    ok2, diff2 = check_pnl_match(d1, d3, max_allowed_diff=1.0)
    assert ok2 is False
    assert diff2 == pytest.approx(1.5)

    d4 = [("2020-01-01", 10.0)]
    ok3, _ = check_pnl_match(d1, d4)
    assert ok3 is False


def test_r16_10_style_industry_expression_not_untouched():
    spec_r16_10 = AlphaSpec(
        id="R16-10",
        round=16,
        expression="rank(group_mean(dividend, 1, industry))",
        settings={"neutralization": "none", "truncation": 0.08, "book_size": 20_000_000.0},
        isolates="",
    )
    df_w = _make_weights_df(100_000.0)
    assert is_untouched_non_industry(spec_r16_10, df_w) is False
    assert references_industry_field(spec_r16_10.expression) is True

    spec_subind = AlphaSpec(
        id="subind_alpha",
        round=1,
        expression="rank(group_mean(dividend, 1, subindustry))",
        settings={"neutralization": "none", "truncation": 0.08, "book_size": 20_000_000.0},
        isolates="",
    )
    assert references_industry_field(spec_subind.expression) is False
    assert is_untouched_non_industry(spec_subind, df_w) is True

    spec_vendor_ind = AlphaSpec(
        id="vendor_ind_alpha",
        round=1,
        expression="rank(group_mean(dividend, 1, vendor_industry))",
        settings={"neutralization": "none", "truncation": 0.08, "book_size": 20_000_000.0},
        isolates="",
    )
    assert references_industry_field(spec_vendor_ind.expression) is False
    assert is_untouched_non_industry(spec_vendor_ind, df_w) is True

    spec_sector = AlphaSpec(
        id="sector_alpha",
        round=1,
        expression="rank(group_mean(dividend, 1, sector))",
        settings={"neutralization": "none", "truncation": 0.08, "book_size": 20_000_000.0},
        isolates="",
    )
    assert references_industry_field(spec_sector.expression) is False
    assert is_untouched_non_industry(spec_sector, df_w) is True


def test_directory_with_only_round_21_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import yaml
    from engine_parity.results import write_result
    from scripts.dev.accept_truncate_parity import main

    runs_root = tmp_path / "isolated_runs"
    runs_root.mkdir()
    round_21_dir = runs_root / "round-21"
    round_21_dir.mkdir()

    eval_data = _create_passing_eval_data()
    for aid in [f"R21-{i:02d}" for i in range(1, 9)]:
        if aid not in eval_data:
            continue
        adata = eval_data[aid]
        if adata.brain:
            write_result(round_21_dir, adata.brain)
        if adata.ours_after:
            out = write_result(round_21_dir / "after", adata.ours_after)
            if adata.after_weights is not None:
                adata.after_weights.write_parquet(out / "weights.parquet")

    mock_yaml_path = tmp_path / "mock_alphas.yaml"
    mock_data = {
        "alphas": [
            {
                "id": a.spec.id,
                "round": a.spec.round,
                "expression": a.spec.expression,
                "settings": {k: v for k, v in a.spec.settings.items() if k in DEFAULT_SETTINGS and v != DEFAULT_SETTINGS[k]},
                "isolates": a.spec.isolates,
            }
            for a in eval_data.values()
        ]
    }
    with open(mock_yaml_path, "w", encoding="utf-8") as f:
        yaml.dump(mock_data, f)

    loaded = load_eval_data(
        results_dir=round_21_dir,
        before_label="before",
        after_label="after",
        alphas_path=mock_yaml_path,
    )
    rows = evaluate_truncate_parity(loaded)
    rows_by_id = {r.id: r for r in rows}

    assert rows_by_id["HAR 60 close (R21-06)"].status == "ĐẠT"
    assert rows_by_id["R16-17"].status == "TRƯỢT"
    assert rows_by_id["alphas.yaml (corr drop)"].status == "TRƯỢT"
    assert "0 alpha đối chứng" in rows_by_id["alphas.yaml (corr drop)"].value
    assert rows_by_id["untouched non-industry (PnL)"].status == "TRƯỢT"
    assert "0 alpha đối chứng" in rows_by_id["untouched non-industry (PnL)"].value

    monkeypatch.setattr(
        "sys.argv",
        [
            "accept_truncate_parity.py",
            "--results",
            str(round_21_dir),
            "--before-label",
            "before",
            "--after-label",
            "after",
            "--alphas",
            str(mock_yaml_path),
        ],
    )
    exit_code = main()
    assert exit_code == 1


def test_alpha_with_brain_missing_after_fails():
    eval_data = _create_passing_eval_data()

    daily_brain = [("2020-01-01", 10.0), ("2020-01-02", 20.0)]
    spec_r2_01 = AlphaSpec("R2-01", 2, "rank(-close)", {"neutralization": "market"}, "test R2-01")
    eval_data["R2-01"] = AlphaData(
        spec=spec_r2_01,
        brain=_make_alpha_result("R2-01", "brain", daily_brain),
        ours_before=None,
        ours_after=None,
    )

    spec_r3_01 = AlphaSpec("R3-01", 3, "rank(volume)", {"neutralization": "market"}, "test R3-01")
    eval_data["R3-01"] = AlphaData(
        spec=spec_r3_01,
        brain=None,
        ours_before=None,
        ours_after=None,
    )

    rows = evaluate_truncate_parity(eval_data)
    rows_by_id = {r.id: r for r in rows}

    corr_row = rows_by_id["alphas.yaml (corr drop)"]
    assert corr_row.status == "TRƯỢT"
    assert "R2-01" in corr_row.explanation
    assert "R3-01" not in corr_row.explanation


def test_compute_max_weight_null_handling():
    df_null = pl.DataFrame({"w": [None, None]}, schema={"w": pl.Float64})
    assert compute_max_weight(df_null, book_size=20_000_000.0) is None

    spec = AlphaSpec("x", 1, "c", {"neutralization": "none", "truncation": 0.08}, "")
    assert is_untouched_non_industry(spec, df_null) is False
