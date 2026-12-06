import ast
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
CHART = ROOT / "k8s/charts/platform"
PREFLIGHT = ROOT / "apps/api/app/db/preflight.py"


def _render(*extra: str) -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(
        ["helm", "template", "alpha-platform", str(CHART), "-n", "platform", *extra],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _gate(docs: list[dict]) -> list[dict]:
    return [d for d in docs if d["kind"] == "Job" and d["metadata"]["name"].endswith("-schema-gate")]


def _preflight_tables() -> set[str]:
    tree = ast.parse(PREFLIGHT.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "EXPECTED_TABLES" for t in node.targets):
            return {c.value for c in ast.walk(node.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    raise AssertionError("không thấy EXPECTED_TABLES trong preflight.py")


def test_gate_is_pre_upgrade_only_hook():
    (job,) = _gate(_render())
    ann = job["metadata"]["annotations"]
    assert ann["helm.sh/hook"] == "pre-upgrade"


def test_gate_keeps_database_init_label_for_netpol():
    (job,) = _gate(_render())
    assert job["metadata"]["labels"]["app.kubernetes.io/component"] == "database-init"
    assert job["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/component"] == "database-init"


def test_gate_requires_exactly_the_tables_preflight_requires():
    (job,) = _gate(_render())
    env = {e["name"]: e["value"] for e in job["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert set(env["REQUIRED_TABLES"].split()) == _preflight_tables()


def test_gate_checks_columns_of_latest_migration():
    (job,) = _gate(_render())
    env = {e["name"]: e["value"] for e in job["spec"]["template"]["spec"]["containers"][0]["env"]}
    cols = set(env["REQUIRED_COLUMNS"].split())
    migrations = [p.read_text() for p in (ROOT / "infra/postgres/migrations").glob("*.sql")]
    assert all(c.count(".") == 2 for c in cols)
    assert cols and all(
        any(f"{s}.{t}" in m and col in m for m in migrations)
        for s, t, col in (c.split(".") for c in cols)
    )
    latest = sorted((ROOT / "infra/postgres/migrations").glob("*.sql"))[-1].read_text()
    assert any(f"{c.rsplit('.', 1)[0]}" in latest and c.split(".")[2] in latest for c in cols)


def test_gate_does_not_retry_failures():
    (job,) = _gate(_render())
    assert job["spec"]["backoffLimit"] == 0


def test_gate_can_be_disabled():
    assert _gate(_render("--set", "database.schemaGate.enabled=false")) == []
