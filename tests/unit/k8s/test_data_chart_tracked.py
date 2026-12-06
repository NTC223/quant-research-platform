import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
VALUES = REPO_ROOT / "k8s/charts/data/values.yaml"
GITIGNORE = REPO_ROOT / ".gitignore"

SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def _make_n(target: str, *args: str) -> str:
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    cmd = ["make", "-n", "-C", str(K8S_DIR), target, *args]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def test_gitignore_reincludes_data_chart():
    lines = [ln.strip() for ln in GITIGNORE.read_text().splitlines()]
    assert "data/" in lines, "dòng `data/` biến mất -- cập nhật test này nếu cố ý"
    assert "!k8s/charts/data/" in lines, (
        "thiếu `!k8s/charts/data/` -- chart data bị `data/` nuốt, không bao giờ vào git"
    )
    assert lines.index("!k8s/charts/data/") > lines.index("data/")


def test_values_have_no_minio_keys():
    values = yaml.safe_load(VALUES.read_text())
    spark_s3 = values["sparkStandalone"]["s3"]
    hive_s3 = values["hive-metastore"]["s3"]
    assert spark_s3["accessKey"] == ""
    assert spark_s3["secretKey"] == ""
    assert hive_s3["accessKey"] == ""
    assert hive_s3["secretKey"] == ""


def test_trino_env_takes_minio_keys_from_secret_not_literal():
    values = yaml.safe_load(VALUES.read_text())
    env = {e["name"]: e for e in values["trino"]["env"]}
    for name, key in (("AWS_ACCESS_KEY_ID", "rootUser"), ("AWS_SECRET_ACCESS_KEY", "rootPassword")):
        assert "value" not in env[name], f"{name} không được là literal trong values.yaml"
        ref = env[name]["valueFrom"]["secretKeyRef"]
        assert ref == {"name": "alpha-data-minio", "key": key}


@pytest.mark.parametrize("target", ["deploy-data", "upgrade-data"])
def test_data_targets_inject_keys_via_temp_file(target):
    out = _make_n(target)
    for needle in ("get secret alpha-data-minio", "rootUser", "rootPassword", "mktemp"):
        assert needle in out, f"{target}: thiếu `{needle}`"
    assert "--set-string sparkStandalone.s3" not in out
    assert "--set sparkStandalone.s3" not in out


def _mock_kubectl(tmp_path: Path) -> Path:
    p = tmp_path / "mock_kubectl.sh"
    p.write_text("#!/bin/sh\nexit 0\n")
    p.chmod(0o755)
    return p


def _mock_helm(tmp_path: Path, log: Path, copy_values: bool) -> Path:
    p = tmp_path / "mock_helm.py"
    p.write_text(
        f"""#!/usr/bin/env python3
import sys
args = sys.argv[1:]
with open({str(log)!r}, "a") as f:
    f.write("ARGV " + " ".join(args) + "\\n")
    if {copy_values!r}:
        for i, a in enumerate(args):
            if a in ("-f", "--values") and i + 1 < len(args):
                with open(args[i + 1]) as vf:
                    f.write("VALUES " + vf.read() + "\\n")
"""
    )
    p.chmod(0o755)
    return p


def _run_make(tmp_path: Path, target: str, extra_env: dict, copy_values: bool, path_prefix: str = ""):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    log = tmp_path / "helm.log"
    env = {"PATH": path_prefix + SAFE_PATH, "HOME": str(tmp_path), **extra_env}
    cmd = [
        "make", "-C", str(K8S_DIR), target,
        f"KUBECTL={_mock_kubectl(tmp_path)}",
        f"HELM={_mock_helm(tmp_path, log, copy_values)}",
    ]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, env=env)
    return res, (log.read_text() if log.exists() else "")


def test_data_target_fails_without_minio_secret(tmp_path):
    res, helm_log = _run_make(tmp_path, "upgrade-data", {}, copy_values=False)
    assert res.returncode != 0
    assert "alpha-data-minio" in res.stderr
    assert "MINIO_ACCESS_KEY" in res.stderr
    assert helm_log == "", "helm không được chạy khi chưa có key"


def test_data_target_env_override(tmp_path):
    res, helm_log = _run_make(
        tmp_path, "upgrade-data",
        {"MINIO_ACCESS_KEY": "a", "MINIO_SECRET_KEY": "b"},
        copy_values=True,
    )
    assert res.returncode == 0, res.stderr
    argv_lines = [ln for ln in helm_log.splitlines() if ln.startswith("ARGV ")]
    assert argv_lines, "helm không được gọi"
    for ln in argv_lines:
        assert "b" not in ln.split()[1:]
        assert "sparkStandalone.s3" not in ln
    payload = helm_log.split("VALUES ", 1)[1].strip()
    data = json.loads(payload)
    for chart in ("sparkStandalone", "hive-metastore"):
        assert data[chart]["s3"] == {"accessKey": "a", "secretKey": "b"}
    assert data["minio"] == {"rootUser": "a", "rootPassword": "b"}


@pytest.mark.parametrize("failing_tool", ["python3", "mktemp", "chmod"])
def test_data_target_aborts_when_temp_file_generation_fails(tmp_path, failing_tool):
    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir()
    fake = fake_bin / failing_tool
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    res, helm_log = _run_make(
        tmp_path, "upgrade-data",
        {"MINIO_ACCESS_KEY": "a", "MINIO_SECRET_KEY": "b"},
        copy_values=True,
        path_prefix=f"{fake_bin}:",
    )
    assert res.returncode != 0, res.stdout
    assert helm_log == "", "helm không được chạy khi sinh file values tạm thất bại"
