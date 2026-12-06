from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]


def _minio_container() -> dict:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(["helm", "template", "alpha-data", "k8s/charts/data", "-n", "data"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    docs = [d for d in yaml.safe_load_all(res.stdout) if d]
    (dep,) = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-data-minio"]
    (c,) = [c for c in dep["spec"]["template"]["spec"]["containers"] if c["name"] == "minio"]
    return c


def test_minio_has_three_probes_on_api_port():
    c = _minio_container()
    for probe, path in (("startupProbe", "/minio/health/live"),
                        ("livenessProbe", "/minio/health/live"),
                        ("readinessProbe", "/minio/health/ready")):
        p = c.get(probe)
        assert p, f"thiếu {probe}"
        assert p["httpGet"]["path"] == path
        assert p["httpGet"]["port"] == 9000


def test_minio_startup_budget_covers_slow_nfs():
    p = _minio_container()["startupProbe"]
    assert p["periodSeconds"] * p["failureThreshold"] >= 300
