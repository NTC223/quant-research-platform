import json
import os
import subprocess

import pytest

pytest.importorskip("pyiceberg")
pytest.importorskip("polars")
pytest.importorskip("asyncpg")

RUN_ID = 100
PANEL = "curated.curated_fields_price_daily"


def _stored():
    sql = (f"select rr.daily_returns::text, r.source_snapshot_ids::text from research.run_result rr join research.alpha_runs r on r.id = rr.run_id where rr.run_id = {RUN_ID}")
    user, db = os.environ.get("POSTGRES_USER"), os.environ.get("POSTGRES_DB")
    if not user or not db:
        pytest.skip("thiếu POSTGRES_USER / POSTGRES_DB")
    out = subprocess.run(["docker", "exec", "postgres", "psql", "-U", user, "-d", db, "-At", "-F", "\t", "-c", sql],
                         capture_output=True, text=True)
    if out.returncode != 0 or not out.stdout.strip():
        pytest.skip(f"không đọc được run {RUN_ID}: {out.stderr[:200]}")
    daily, snapshots = out.stdout.rstrip("\n").split("\t")
    return json.loads(daily), json.loads(snapshots)


def test_cli_reproduces_the_daily_pnl_of_a_stored_simulation():
    from pyiceberg.catalog import load_catalog
    from engine_parity.alphas import DEFAULT_SETTINGS, AlphaSpec
    from engine_parity.runner import run_alpha

    stored_daily, stored_snapshots = _stored()
    spec = AlphaSpec(id=f"MOC-{RUN_ID}", round=0, expression="rank(-returns)", settings=dict(DEFAULT_SETTINGS), isolates="mốc")
    result, _weights = run_alpha(spec, catalog=load_catalog("default"))
    if result.provenance["source_snapshot_ids"][PANEL] != stored_snapshots[PANEL]:
        pytest.skip(f"build mới nhất khác build của run {RUN_ID}")

    ours = dict(result.daily)
    assert list(ours) == stored_daily["dates"]
    worst = max(abs(ours[d] - v) / max(abs(v), 1.0) for d, v in zip(stored_daily["dates"], stored_daily["values"]))
    assert worst < 1e-9, worst
