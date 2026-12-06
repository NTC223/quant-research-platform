import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]


def _render(extra: list[str] | None = None) -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = [
        "helm", "template", "alpha-platform", str(REPO_ROOT / "k8s/charts/platform"),
        "-n", "platform", "--set", "externalSecrets.enabled=false",
    ]
    cmd.extend(extra or [])
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _worker_deployment(docs: list[dict]) -> dict:
    found = [
        d for d in docs
        if d.get("kind") == "Deployment"
        and d["spec"]["selector"]["matchLabels"].get("app.kubernetes.io/name") == "worker"
    ]
    assert len(found) == 1, "Expected exactly 1 worker Deployment"
    return found[0]


def _worker_configmap(docs: list[dict]) -> dict:
    found = [
        d for d in docs
        if d.get("kind") == "ConfigMap" and "KAFKA_CONSUMER_GROUP" in (d.get("data") or {})
    ]
    assert len(found) == 1, "Expected exactly 1 worker ConfigMap"
    return found[0]


def test_worker_pods_require_different_nodes():
    dep = _worker_deployment(_render())
    pod_spec = dep["spec"]["template"]["spec"]
    anti = pod_spec["affinity"]["podAntiAffinity"]
    assert "preferredDuringSchedulingIgnoredDuringExecution" not in anti
    terms = anti["requiredDuringSchedulingIgnoredDuringExecution"]
    assert len(terms) == 1
    term = terms[0]
    assert term["topologyKey"] == "kubernetes.io/hostname"
    assert term["labelSelector"]["matchLabels"] == dep["spec"]["selector"]["matchLabels"]


def test_worker_rollout_never_surges():
    rolling = _worker_deployment(_render())["spec"]["strategy"]["rollingUpdate"]
    assert rolling["maxSurge"] == 0
    assert rolling["maxUnavailable"] == 1


def test_worker_grace_exceeds_drain():
    docs = _render()
    grace = _worker_deployment(docs)["spec"]["template"]["spec"]["terminationGracePeriodSeconds"]
    drain = _worker_configmap(docs)["data"]["WORKER_DRAIN_SECONDS"]
    assert grace == 900
    assert drain == "840"
    assert grace - int(drain) >= 60


def test_simulation_timeout_is_explicit_and_tight():
    data = _worker_configmap(_render())["data"]
    assert data["SIMULATION_TIMEOUT_SECONDS"] == "600"


def test_worker_rolls_when_its_configmap_changes():
    def checksum(extra: list[str]) -> str:
        dep = _worker_deployment(_render(extra))
        return dep["spec"]["template"]["metadata"]["annotations"]["checksum/worker-config"]

    base = checksum([])
    changed = checksum(["--set-string", "worker.configmap.data.SIMULATION_TIMEOUT_SECONDS=20"])
    assert base != changed
