from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
HOSTS_FILE = K8S_DIR / "hosts"
INGRESS_DIR = K8S_DIR / "infra" / "ingress"

LB_IP = "192.168.145.93"

CHARTS_WITH_INGRESS = [
    ("alpha-platform", "k8s/charts/platform", "platform"),
    ("alpha-auth", "k8s/charts/auth", "auth"),
]


def _hosts_entries() -> list[tuple[str, str]]:
    entries = []
    for line in HOSTS_FILE.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        ip, *names = line.split()
        entries.extend((ip, n) for n in names)
    return entries


def _ingress_hosts(docs) -> set[str]:
    return {
        rule["host"]
        for d in docs
        if d and d.get("kind") == "Ingress"
        for rule in d["spec"].get("rules", [])
        if rule.get("host")
    }


def _raw_ingress_hosts() -> set[str]:
    hosts = set()
    for f in sorted(INGRESS_DIR.glob("*.yaml")):
        hosts |= _ingress_hosts(yaml.safe_load_all(f.read_text()))
    return hosts


def _chart_ingress_hosts() -> set[str]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    hosts = set()
    for release, chart, ns in CHARTS_WITH_INGRESS:
        out = subprocess.run(
            ["helm", "template", release, str(REPO_ROOT / chart), "-n", ns],
            cwd=REPO_ROOT, capture_output=True, text=True, check=True,
        ).stdout
        hosts |= _ingress_hosts(yaml.safe_load_all(out))
    return hosts


def test_hosts_file_points_every_name_to_load_balancer():
    entries = _hosts_entries()
    assert entries, "k8s/hosts không có dòng nào"
    assert {ip for ip, _ in entries} == {LB_IP}


def test_hosts_file_has_no_duplicate_names():
    names = [n for _, n in _hosts_entries()]
    assert len(names) == len(set(names))


def test_hosts_file_covers_raw_ingress_hosts():
    missing = _raw_ingress_hosts() - {n for _, n in _hosts_entries()}
    assert not missing, f"k8s/hosts thiếu domain có Ingress trong k8s/infra/ingress/: {sorted(missing)}"


def test_hosts_file_covers_chart_ingress_hosts():
    missing = _chart_ingress_hosts() - {n for _, n in _hosts_entries()}
    assert not missing, f"k8s/hosts thiếu domain có Ingress do chart render: {sorted(missing)}"


def test_hosts_file_has_no_stale_names():
    known = _raw_ingress_hosts() | _chart_ingress_hosts()
    stale = {n for _, n in _hosts_entries()} - known
    assert not stale, f"k8s/hosts có domain không còn Ingress nào: {sorted(stale)}"
