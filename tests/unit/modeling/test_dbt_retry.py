import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest


def _create_fake_dbt(tmp_path: Path, script_content: str) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    dbt_path = bin_dir / "dbt"
    dbt_path.write_text(script_content, encoding="utf-8")
    dbt_path.chmod(dbt_path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return bin_dir


def test_dbt_retry_transient_then_success(tmp_path, monkeypatch):
    target_dir = tmp_path / "target"
    target_dir.mkdir(parents=True, exist_ok=True)
    run_results_file = target_dir / "run_results.json"
    state_file = tmp_path / "call_state.txt"
    log_file = tmp_path / "calls.log"

    script = f"""#!/usr/bin/env python3
import json
import sys
from pathlib import Path

state_file = Path("{state_file}")
log_file = Path("{log_file}")
run_results = Path("{run_results_file}")

count = int(state_file.read_text().strip()) if state_file.exists() else 0
count += 1
state_file.write_text(str(count))

with log_file.open("a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")

if count == 1:
    # Lượt 1: lỗi thoáng qua
    print("RuntimeIOException: Failed to open file: credentials requested after provider list was closed")
    data = {{
        "metadata": {{"dbt_version": "1.8.0"}},
        "results": [
            {{"unique_id": "model.alpha.model_a", "status": "success"}},
            {{"unique_id": "model.alpha.model_b", "status": "success"}},
            {{"unique_id": "model.alpha.model_c", "status": "error"}},
        ]
    }}
    run_results.write_text(json.dumps(data))
    sys.exit(1)
else:
    # Lượt 2: dbt retry thành công cho node_c
    print("Completed successfully")
    data = {{
        "metadata": {{"dbt_version": "1.8.0"}},
        "results": [
            {{"unique_id": "model.alpha.model_c", "status": "success"}},
        ]
    }}
    run_results.write_text(json.dumps(data))
    sys.exit(0)
"""
    bin_dir = _create_fake_dbt(tmp_path, script)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["PYTHONPATH"] = f".:{env.get('PYTHONPATH', '')}"

    cmd = [
        sys.executable,
        "-m",
        "pipelines.modeling.dbt_retry",
        "--sleep",
        "0.01",
        "--",
        "build",
        "--target-path",
        str(target_dir),
    ]

    res = subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=str(Path.cwd()))
    assert res.returncode == 0, f"STDOUT: {res.stdout}\nSTDERR: {res.stderr}"
    assert "provider list was closed" in res.stdout
    assert "Completed successfully" in res.stdout

    calls = log_file.read_text().strip().splitlines()
    assert len(calls) == 2, f"Kỳ vọng gọi 2 lần, thực tế: {calls}"
    assert calls[0].startswith("build")
    assert calls[1].startswith("retry")
    assert f"--target-path {target_dir}" in calls[1]

    final_data = json.loads(run_results_file.read_text())
    results_by_id = {r["unique_id"]: r["status"] for r in final_data["results"]}
    assert len(results_by_id) == 3
    assert results_by_id["model.alpha.model_a"] == "success"
    assert results_by_id["model.alpha.model_b"] == "success"
    assert results_by_id["model.alpha.model_c"] == "success"


def test_dbt_retry_deterministic_failure_no_retry(tmp_path):
    target_dir = tmp_path / "target"
    target_dir.mkdir(parents=True, exist_ok=True)
    run_results_file = target_dir / "run_results.json"
    state_file = tmp_path / "call_state.txt"
    log_file = tmp_path / "calls.log"

    script = f"""#!/usr/bin/env python3
import json
import sys
from pathlib import Path

state_file = Path("{state_file}")
log_file = Path("{log_file}")
run_results = Path("{run_results_file}")

count = int(state_file.read_text().strip()) if state_file.exists() else 0
count += 1
state_file.write_text(str(count))

with log_file.open("a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")

print("FAIL 1 assert_price_returns_match_vendor_adjusted_close")
data = {{
    "metadata": {{"dbt_version": "1.8.0"}},
    "results": [
        {{"unique_id": "test.alpha.assert_price", "status": "fail"}},
    ]
}}
run_results.write_text(json.dumps(data))
sys.exit(1)
"""
    bin_dir = _create_fake_dbt(tmp_path, script)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["PYTHONPATH"] = f".:{env.get('PYTHONPATH', '')}"

    cmd = [
        sys.executable,
        "-m",
        "pipelines.modeling.dbt_retry",
        "--sleep",
        "0.01",
        "--",
        "test",
        "--target-path",
        str(target_dir),
    ]

    res = subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=str(Path.cwd()))
    assert res.returncode == 1
    assert "FAIL 1 assert_price" in res.stdout

    calls = log_file.read_text().strip().splitlines()
    assert len(calls) == 1, "Lỗi tất định không được gọi retry"


def test_dbt_retry_transient_exhausts_retries(tmp_path):
    target_dir = tmp_path / "target"
    target_dir.mkdir(parents=True, exist_ok=True)
    state_file = tmp_path / "call_state.txt"
    log_file = tmp_path / "calls.log"

    script = f"""#!/usr/bin/env python3
import sys
from pathlib import Path

state_file = Path("{state_file}")
log_file = Path("{log_file}")

count = int(state_file.read_text().strip()) if state_file.exists() else 0
count += 1
state_file.write_text(str(count))

with log_file.open("a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")

print("java.net.SocketTimeoutException: Read timed out")
sys.exit(1)
"""
    bin_dir = _create_fake_dbt(tmp_path, script)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["PYTHONPATH"] = f".:{env.get('PYTHONPATH', '')}"

    cmd = [
        sys.executable,
        "-m",
        "pipelines.modeling.dbt_retry",
        "--max-retries",
        "2",
        "--sleep",
        "0.01",
        "--",
        "build",
        "--project-dir",
        "/custom/project",
        "--profiles-dir",
        "/custom/profiles",
        "--target-path",
        str(target_dir),
    ]

    res = subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=str(Path.cwd()))
    assert res.returncode == 1

    calls = log_file.read_text().strip().splitlines()
    assert len(calls) == 3, f"Kỳ vọng 1 lần gốc + 2 lần retry = 3 lần gọi, thực tế: {len(calls)}"
    assert calls[0].startswith("build")
    assert calls[1].startswith("retry")
    assert calls[2].startswith("retry")
    for call in calls[1:]:
        assert f"--target-path {target_dir}" in call
        assert "--project-dir /custom/project" in call
        assert "--profiles-dir /custom/profiles" in call
