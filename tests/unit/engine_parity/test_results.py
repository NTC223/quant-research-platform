from engine_parity.results import AlphaResult, read_result, write_result


def test_round_trip(tmp_path):
    result = AlphaResult(
        alpha_id="R1-04", side="ours",
        daily=[("2019-01-02", 10.0), ("2019-01-03", -4.0)],
        yearly={2019: {"sharpe": 1.5, "turnover": 1.3, "returns": 0.2, "drawdown": 0.05, "margin": 0.0003,
                       "fitness": 0.5, "long_count": 1500, "short_count": 1500, "pnl": 6.0}},
        summary={"sharpe": 1.5}, provenance={"data_build_id": "b1"},
    )
    write_result(tmp_path, result)
    assert (tmp_path / "ours" / "R1-04" / "pnl_daily.csv").read_text().splitlines() == [
        "date,pnl,cum_pnl", "2019-01-02,10.0,10.0", "2019-01-03,-4.0,6.0",
    ]
    assert read_result(tmp_path, "ours", "R1-04") == result


def test_result_without_daily_series_round_trips(tmp_path):
    result = AlphaResult(alpha_id="R1-01", side="brain", daily=[], yearly={}, summary={}, provenance={"has_daily": False})
    write_result(tmp_path, result)
    assert read_result(tmp_path, "brain", "R1-01") == result


def test_pnl_daily_csv_has_no_carriage_returns(tmp_path):
    result = AlphaResult(
        alpha_id="R1-04",
        side="ours",
        daily=[("2019-01-02", 10.0), ("2019-01-03", -4.0)],
        yearly={},
        summary={},
        provenance={},
    )
    write_result(tmp_path, result)
    content = (tmp_path / "ours" / "R1-04" / "pnl_daily.csv").read_bytes()
    assert b"\r" not in content

