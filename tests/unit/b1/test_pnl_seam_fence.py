import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[3]


def test_daily_returns_is_read_in_exactly_one_place():
    hits = []
    for p in list((ROOT / "apps").rglob("*.py")):
        if p.name == "pnl.py" or "/tests/" in str(p) or "__pycache__" in str(p):
            continue
        if "daily_returns" in p.read_text():
            hits.append(str(p.relative_to(ROOT)))
    allowed = {
        "apps/worker/app/services/result_writer.py",
        "apps/worker/app/db/run_result.py",
        "apps/api/app/db/run_result.py",
        "apps/api/app/schemas/alpha.py",
        "apps/api/app/workers/blob_eviction_job.py",
        "apps/api/app/db/alpha.py",
    }
    assert set(hits) == allowed, (
        f"daily_returns bị đọc ngoài load_pnl_series: {sorted(set(hits) - allowed)}")
