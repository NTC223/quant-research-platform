import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]

KEDA_QUERY = (
    "select count(*) from research.alpha_runs where status in ('queued','running') "
    "and created_at > now() - interval '45 minutes'"
)


def _render(extra: list[str] | None = None, external_secrets: bool = False) -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = [
        "helm", "template", "alpha-platform", str(REPO_ROOT / "k8s/charts/platform"),
        "-n", "platform", "--set", f"externalSecrets.enabled={str(external_secrets).lower()}",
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


def _one(docs: list[dict], kind: str) -> dict:
    found = [d for d in docs if d.get("kind") == kind]
    assert len(found) == 1, f"Expected exactly 1 {kind}, got {len(found)}"
    return found[0]


KEDA_ON = ["--set", "worker.keda.enabled=true"]
KEDA_OFF = ["--set", "worker.keda.enabled=false"]


def test_keda_disabled_renders_nothing_and_keeps_replicas():
    docs = _render(KEDA_OFF)
    kinds = {d.get("kind") for d in docs}
    assert "ScaledObject" not in kinds
    assert "TriggerAuthentication" not in kinds
    assert _worker_deployment(docs)["spec"]["replicas"] == 2


def test_keda_enabled_scaledobject_values():
    docs = _render(KEDA_ON)
    so = _one(docs, "ScaledObject")
    spec = so["spec"]
    assert so["metadata"]["name"] == "alpha-worker"
    assert so["metadata"]["namespace"] == "platform"
    assert spec["scaleTargetRef"]["name"] == _worker_deployment(docs)["metadata"]["name"]
    assert spec["minReplicaCount"] == 2
    assert spec["maxReplicaCount"] == 3
    assert spec["pollingInterval"] == 15
    scale_down = spec["advanced"]["horizontalPodAutoscalerConfig"]["behavior"]["scaleDown"]
    assert scale_down["stabilizationWindowSeconds"] == 300
    assert scale_down["policies"] == [{"type": "Pods", "value": 1, "periodSeconds": 60}]
    assert len(spec["triggers"]) == 1
    trig = spec["triggers"][0]
    assert trig["type"] == "postgresql"
    md = trig["metadata"]
    assert md["targetQueryValue"] == "1"
    assert md["query"] == KEDA_QUERY
    assert md["userName"] == "keda_reader"
    assert md["dbName"] == "alpha_app"
    assert md["host"] == "postgres-service.platform.svc.cluster.local"
    assert md["port"] == "5432"
    assert md["sslmode"] == "disable"
    assert trig["authenticationRef"]["name"] == "alpha-worker-keda-pg"

    ta = _one(docs, "TriggerAuthentication")
    assert ta["metadata"]["name"] == "alpha-worker-keda-pg"
    assert ta["metadata"]["namespace"] == "platform"
    assert ta["spec"]["secretTargetRef"] == [
        {"parameter": "password", "name": "alpha-worker-keda-pg", "key": "password"}
    ]


def test_keda_enabled_drops_replicas():
    dep = _worker_deployment(_render(KEDA_ON))
    assert "replicas" not in dep["spec"]


def test_keda_external_secret():
    docs = _render(KEDA_ON, external_secrets=True)
    ess = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "ExternalSecret"}
    assert "alpha-worker-keda-pg" in ess
    es = ess["alpha-worker-keda-pg"]["spec"]
    assert es["dataFrom"][0]["extract"]["key"] == "platform/worker-keda-pg"
    assert es["target"] == {"name": "alpha-worker-keda-pg", "creationPolicy": "Owner"}
    assert es["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}

    off = _render(KEDA_OFF, external_secrets=True)
    assert "alpha-worker-keda-pg" not in {
        d["metadata"]["name"] for d in off if d.get("kind") == "ExternalSecret"
    }


def test_db_netpol_allows_keda_operator():
    docs = _render()
    np = [
        d for d in docs
        if d.get("kind") == "NetworkPolicy" and d["metadata"]["name"] == "allow-api-db"
    ]
    assert len(np) == 1
    want = {
        "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "keda"}},
        "podSelector": {"matchLabels": {"app.kubernetes.io/name": "keda-operator"}},
    }
    rules = [
        r for r in np[0]["spec"]["ingress"]
        if want in r["from"] and any(p["port"] == 5432 for p in r["ports"])
    ]
    assert rules, "allow-api-db phải có peer namespace keda + pod keda-operator trên cổng 5432"
