import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from engine_parity.alphas import AlphaSpec, DEFAULT_SETTINGS
from engine_parity.results import AlphaResult, write_result
from tests.unit.engine_parity.har_fixtures import (
    _alpha,
    _entry,
    _har,
    _pnl,
    _yearly,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
CLI_SCRIPT = REPO_ROOT / "scripts" / "dev" / "engine_parity.py"

YEAR = {
    "sharpe": 1.0, "turnover": 1.3, "returns": 0.2, "drawdown": 0.05, "margin": 0.0003, "fitness": 0.5,
    "long_count": 1500, "short_count": 1500, "pnl": 10.0,
}


def _run_cli(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    base_env = os.environ.copy()
    base_env["PYTHONPATH"] = str(REPO_ROOT / "packages")
    if env:
        base_env.update(env)
    return subprocess.run(
        [sys.executable, str(CLI_SCRIPT), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=base_env,
    )


def test_cli_ingest_success_creates_yearly_and_exits_0(tmp_path: Path):
    har_content = _har(
        _alpha("abc", "rank(-returns)"),
        _pnl("abc", [["2019-01-02", 100.0]]),
        _yearly("abc", [["2019", 5.0, 20000000, 1555, 1556, 1.2936, 0.96, 0.0744, 0.0487, 0.000115, 0.23, "TRAIN"]]),
    )
    har_file = tmp_path / "test.har"
    har_file.write_text(json.dumps(har_content), encoding="utf-8")

    alphas_data = {
        "alphas": [
            {
                "id": "R1-04",
                "round": 1,
                "expression": "rank(-returns)",
                "isolates": "mốc returns",
            }
        ]
    }
    alphas_file = tmp_path / "alphas.yaml"
    alphas_file.write_text(yaml.safe_dump(alphas_data), encoding="utf-8")

    out_dir = tmp_path / "runs"
    proc = _run_cli(
        "ingest",
        "--round", "1",
        "--har", str(har_file),
        "--alphas", str(alphas_file),
        "--out", str(out_dir),
    )

    assert proc.returncode == 0, f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
    yearly_json = out_dir / "round-1" / "brain" / "R1-04" / "yearly.json"
    assert yearly_json.exists()


def test_cli_ingest_settings_mismatch_exits_2_and_writes_nothing(tmp_path: Path):
    har_content = _har(
        _alpha("abc", "rank(-returns)", neutralization="SUBINDUSTRY"),
    )
    har_file = tmp_path / "bad.har"
    har_file.write_text(json.dumps(har_content), encoding="utf-8")

    alphas_data = {
        "alphas": [
            {
                "id": "R1-04",
                "round": 1,
                "expression": "rank(-returns)",
                "isolates": "mốc returns",
            }
        ]
    }
    alphas_file = tmp_path / "alphas.yaml"
    alphas_file.write_text(yaml.safe_dump(alphas_data), encoding="utf-8")

    out_dir = tmp_path / "runs"
    proc = _run_cli(
        "ingest",
        "--round", "1",
        "--har", str(har_file),
        "--alphas", str(alphas_file),
        "--out", str(out_dir),
    )

    assert proc.returncode == 2
    assert "neutralization" in proc.stderr
    brain_dir = out_dir / "round-1" / "brain"
    assert not brain_dir.exists()


def test_cli_compare_generates_report_when_both_sides_exist(tmp_path: Path):
    round_no = 1
    label = "current"
    runs_dir = tmp_path / "runs"

    spec = AlphaSpec(id="R1-04", round=round_no, expression="rank(-returns)", settings=dict(DEFAULT_SETTINGS), isolates="mốc returns")
    alphas_file = tmp_path / "alphas.yaml"
    alphas_file.write_text(
        yaml.safe_dump({"alphas": [{"id": spec.id, "round": spec.round, "expression": spec.expression, "isolates": spec.isolates}]}),
        encoding="utf-8",
    )

    ours_res = AlphaResult(
        alpha_id="R1-04",
        side="ours",
        daily=[("2019-01-02", 1.0), ("2019-01-03", 2.0)],
        yearly={2019: dict(YEAR)},
        summary=dict(YEAR),
        provenance={"window": ["2019-01-01", "2023-12-31"]},
    )
    brain_res = AlphaResult(
        alpha_id="R1-04",
        side="brain",
        daily=[("2019-01-02", 1.5), ("2019-01-03", 2.5)],
        yearly={2019: dict(YEAR)},
        summary=dict(YEAR),
        provenance={"window": ["2019-01-01", "2023-12-31"], "has_daily": True},
    )

    write_result(runs_dir / f"round-{round_no}", brain_res)
    write_result(runs_dir / f"round-{round_no}" / label, ours_res)

    proc = _run_cli(
        "compare",
        "--round", str(round_no),
        "--label", label,
        "--alphas", str(alphas_file),
        "--out", str(runs_dir),
    )

    assert proc.returncode == 0, f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
    report_path = runs_dir / f"round-{round_no}" / label / "report.md"
    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "R1-04" in content


def test_cli_compare_with_missing_brain_alpha_includes_section_and_exits_0(tmp_path: Path):
    round_no = 1
    label = "current"
    runs_dir = tmp_path / "runs"

    alphas_file = tmp_path / "alphas.yaml"
    alphas_file.write_text(
        yaml.safe_dump({
            "alphas": [
                {"id": "R1-01", "round": 1, "expression": "1", "isolates": "universe", "settings": {"neutralization": "none"}},
                {"id": "R1-04", "round": 1, "expression": "rank(-returns)", "isolates": "mốc returns"},
            ]
        }),
        encoding="utf-8",
    )

    ours_res = AlphaResult(
        alpha_id="R1-01",
        side="ours",
        daily=[("2019-01-02", 1.0)],
        yearly={2019: dict(YEAR)},
        summary=dict(YEAR),
        provenance={"window": ["2019-01-01", "2023-12-31"]},
    )
    write_result(runs_dir / f"round-{round_no}" / label, ours_res)

    proc = _run_cli(
        "compare",
        "--round", str(round_no),
        "--label", label,
        "--alphas", str(alphas_file),
        "--out", str(runs_dir),
    )

    assert proc.returncode == 0, f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
    report_path = runs_dir / f"round-{round_no}" / label / "report.md"
    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "Chưa có số BRAIN" in content
    assert "R1-01" in content


def test_cli_ingest_multiple_har_flags_ingests_all_alphas(tmp_path: Path):
    har1_content = _har(
        _alpha("a1", "rank(-returns)"),
        _pnl("a1", [["2019-01-02", 100.0]]),
        _yearly("a1", [["2019", 5.0, 20000000, 1555, 1556, 1.2936, 0.96, 0.0744, 0.0487, 0.000115, 0.23, "TRAIN"]]),
    )
    har1_file = tmp_path / "test1.har"
    har1_file.write_text(json.dumps(har1_content), encoding="utf-8")

    har2_content = _har(
        _alpha("a2", "-close"),
        _pnl("a2", [["2019-01-02", 50.0]]),
        _yearly("a2", [["2019", 2.0, 20000000, 1500, 1500, 1.0, 0.5, 0.05, 0.03, 0.0001, 0.1, "TRAIN"]]),
    )
    har2_file = tmp_path / "test2.har"
    har2_file.write_text(json.dumps(har2_content), encoding="utf-8")

    alphas_data = {
        "alphas": [
            {
                "id": "R1-04",
                "round": 1,
                "expression": "rank(-returns)",
                "isolates": "mốc returns",
            },
            {
                "id": "R1-02",
                "round": 1,
                "expression": "-close",
                "isolates": "mốc close",
            },
        ]
    }
    alphas_file = tmp_path / "alphas.yaml"
    alphas_file.write_text(yaml.safe_dump(alphas_data), encoding="utf-8")

    out_dir = tmp_path / "runs"
    proc = _run_cli(
        "ingest",
        "--round", "1",
        "--har", str(har1_file),
        "--har", str(har2_file),
        "--alphas", str(alphas_file),
        "--out", str(out_dir),
    )

    assert proc.returncode == 0, f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
    assert (out_dir / "round-1" / "brain" / "R1-04").is_dir()
    assert (out_dir / "round-1" / "brain" / "R1-02").is_dir()

