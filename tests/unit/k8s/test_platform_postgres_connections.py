import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
NS = "platform"


def _postgres_args(*extra):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    res = subprocess.run(
        ["helm", "template", "alpha-platform", "k8s/charts/platform", "-n", NS, *extra],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    for d in yaml.safe_load_all(res.stdout):
        if d and d.get("kind") == "StatefulSet" and d["metadata"]["name"] == "postgres":
            ctr = d["spec"]["template"]["spec"]["containers"]
            return [c for c in ctr if c["name"] == "postgres"][0].get("args") or []
    raise AssertionError("không thấy StatefulSet postgres trong chart render")


def test_postgres_max_connections_200_by_default():
    args = _postgres_args()
    assert "max_connections=200" in args, args
    assert args[args.index("max_connections=200") - 1] == "-c"


def test_postgres_no_max_connections_arg_when_unset():
    args = _postgres_args("--set", "database.maxConnections=null")
    assert not any("max_connections" in a for a in args), args
