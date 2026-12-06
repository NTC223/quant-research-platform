import pathlib

_EXPECTED_WRITABLE = {
    "sharpe", "margin", "mdd", "hitrate", "returns", "volatility", "turnover",
    "fitness", "subuniverse_sharpe",
    "daily_returns", "positions", "train_test_metrics",
    "yearly_metrics", "weight_distribution", "is_gate",
}


def test_worker_run_result_whitelist_matches_expected():
    from app.db.run_result import WRITABLE
    assert WRITABLE == _EXPECTED_WRITABLE


def test_api_and_worker_whitelists_match():
    root = pathlib.Path(__file__).resolve().parents[3]
    api_src = (root / "apps/api/app/db/run_result.py").read_text()
    from app.db.run_result import WRITABLE
    for col in WRITABLE:
        assert f'"{col}"' in api_src, f"apps/api/app/db/run_result.py thiếu cột: {col}"
