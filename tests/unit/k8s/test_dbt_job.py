import base64
import os
from pathlib import Path
import shlex
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
INFRA_DIR = K8S_DIR / "infra"


def _render(name: str, cmd: str) -> dict:
    job_template = (INFRA_DIR / "dbt" / "dbt-job.yaml").read_text()
    b64 = base64.b64encode(cmd.encode()).decode()
    rendered = job_template.replace("__NAME__", name).replace("__CMD_B64__", b64)
    return yaml.safe_load(rendered)


def _override_image() -> str:
    override_file = K8S_DIR / "charts" / "airflow" / "values-override.yaml"
    data = yaml.safe_load(override_file.read_text())
    repo = data["images"]["airflow"]["repository"]
    tag = data["images"]["airflow"]["tag"]
    return f"{repo}:{tag}"


def _env(c: dict, name: str) -> str:
    for item in c.get("env", []):
        if item.get("name") == name:
            return item.get("value", "")
    return ""


def _run_make_dbt(tmp_path: Path, cmd: str, job_failed: bool) -> subprocess.CompletedProcess:
    mock_script = tmp_path / "mock_kubectl.py"
    applied_file = tmp_path / "applied.yaml"
    failed_val = "True" if job_failed else "False"
    script_content = f"""#!/usr/bin/env python3
import sys
from pathlib import Path

args = sys.argv[1:]
args_str = " ".join(args)

if "apply" in args:
    content = sys.stdin.read()
    Path("{applied_file}").write_text(content)
    sys.exit(0)

if "get" in args and "pod" in args:
    if {failed_val}:
        print("Failed")
    else:
        print("Running")
    sys.exit(0)

if "logs" in args:
    if {failed_val}:
        print("boom")
    else:
        print("All checks passed!")
    sys.exit(0)

if "get" in args and "job" in args:
    if "succeeded" in args_str:
        if {failed_val}:
            print("")
        else:
            print("1")
        sys.exit(0)
    if "failed" in args_str:
        if {failed_val}:
            print("1")
        else:
            print("")
        sys.exit(0)

sys.exit(0)
"""
    mock_script.write_text(script_content)
    mock_script.chmod(0o755)

    return subprocess.run(
        ["make", "-C", str(K8S_DIR), "dbt", f"CMD={cmd}", f"KUBECTL={mock_script}"],
        capture_output=True,
        text=True,
    )


def _applied_yaml(tmp_path: Path) -> dict:
    applied_file = tmp_path / "applied.yaml"
    return yaml.safe_load(applied_file.read_text())


def test_job_shape():
    job = _render("dbt-x", "debug")
    assert job["kind"] == "Job" and job["metadata"]["namespace"] == "airflow"
    assert job["spec"]["backoffLimit"] == 0
    assert job["spec"]["ttlSecondsAfterFinished"] == 3600
    pod = job["spec"]["template"]["spec"]
    assert pod["restartPolicy"] == "Never"
    assert pod["imagePullSecrets"] == [{"name": "regcred"}]
    c = pod["containers"][0]
    assert c["image"] == _override_image()
    env = {e["name"]: e.get("value") for e in c["env"]}
    assert env["DBT_PROFILES_DIR"] == "/workspace/analytics/dbt"
    assert env["DBT_TARGET_PATH"] == "/tmp/dbt-target"
    assert env["DBT_LOG_PATH"] == "/tmp/dbt-logs"
    assert {"secretRef": {"name": "airflow-runtime-env"}} in c["envFrom"]
    assert c["resources"]["limits"] == {"cpu": "1", "memory": "1Gi"}
    assert job["metadata"]["labels"]["app.kubernetes.io/name"] == "dbt-runner"


@pytest.mark.parametrize(
    "cmd",
    [
        "debug",
        "build -s tag:layer::curated",
        """build --vars '{"env_standardize": "tmp_x"}' -s a|b & c/d""",
    ],
)
def test_cmd_roundtrip_through_bash(cmd, tmp_path):
    job = _render("dbt-x", cmd)
    c = job["spec"]["template"]["spec"]["containers"][0]
    fake = tmp_path / "dbt"
    fake.write_text('#!/bin/sh\nfor a in "$@"; do echo "$a"; done\n')
    fake.chmod(0o755)
    script = c["command"][2].replace("cd /workspace/analytics/dbt && ", "")
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "DBT_ARGS_B64": _env(c, "DBT_ARGS_B64")}
    out = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=True).stdout
    assert out.splitlines() == shlex.split(cmd)


def test_make_dbt_requires_cmd():
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    res = subprocess.run(["make", "-C", str(K8S_DIR), "dbt", "KUBECTL=false"], capture_output=True, text=True)
    assert res.returncode != 0 and "CMD" in res.stderr


def test_make_dbt_applies_job_and_propagates_failure(tmp_path):
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    res = _run_make_dbt(tmp_path, cmd="build -s x", job_failed=True)
    assert res.returncode != 0
    applied = _applied_yaml(tmp_path)
    assert applied["kind"] == "Job" and applied["metadata"]["name"].startswith("dbt-")
    assert "__CMD_B64__" not in yaml.safe_dump(applied)


def test_make_dbt_success_exit_zero(tmp_path):
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    res = _run_make_dbt(tmp_path, cmd="debug", job_failed=False)
    assert res.returncode == 0


def test_make_dbt_clean_uses_label():
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    out = subprocess.run(
        ["make", "-n", "-C", str(K8S_DIR), "dbt-clean"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "delete job" in out and "app.kubernetes.io/name=dbt-runner" in out and "-n airflow" in out
