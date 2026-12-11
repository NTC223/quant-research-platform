import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
ANN = "nginx.ingress.kubernetes.io/"


@lru_cache(maxsize=None)
def _render(values_file):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    cmd = ["helm", "template", "alpha-platform", "k8s/charts/platform", "-n", "platform"]
    if values_file:
        cmd += ["-f", values_file]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return tuple(d for d in yaml.safe_load_all(res.stdout) if d)


@pytest.mark.parametrize("values_file", [None, "k8s/charts/platform/values-preprod.yaml"])
def test_api_path_ingress_disables_nginx_upstream_retry(values_file):
    api = [
        d
        for d in _render(values_file)
        if d["kind"] == "Ingress"
        and any(p["path"] == "/api" for r in d["spec"]["rules"] for p in r["http"]["paths"])
    ]
    assert api, "không thấy Ingress route /api"
    for ing in api:
        assert ing["metadata"]["annotations"].get(ANN + "proxy-next-upstream-tries") == "1"
