import json
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
CF_DIR = K8S_DIR / "infra" / "cloudflared"
CREDS_TO_KV = CF_DIR / "creds-to-kv.py"


def _load(relpath: str) -> list[dict]:
    return [d for d in yaml.safe_load_all((REPO_ROOT / relpath).read_text()) if d is not None]


def _make_n(target: str, *extra: str) -> str:
    if shutil.which("make") is None:
        pytest.skip("make binary not found")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target, *extra],
                         capture_output=True, text=True, check=True)
    return res.stdout


def _of_kind(kind: str) -> dict:
    docs = [d for f in sorted(CF_DIR.glob("*.yaml")) for d in yaml.safe_load_all(f.read_text()) if d]
    (doc,) = [d for d in docs if d.get("kind") == kind]
    return doc


def _configmap() -> dict:
    return _of_kind("ConfigMap")


def _deployment() -> dict:
    return _of_kind("Deployment")


def _namespace_names() -> set[str]:
    return {d["metadata"]["name"] for d in _load("k8s/infra/namespaces.yaml")}


def _run_creds(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["python3", "-I", str(CREDS_TO_KV), str(path)], capture_output=True, text=True)


def test_tunnel_routes_only_wildcard_then_404():
    cfg = yaml.safe_load(_configmap()["data"]["config.yaml"])
    assert "tunnel" not in cfg
    assert cfg["credentials-file"] == "/etc/cloudflared/creds/credentials.json"
    assert cfg["ingress"] == [
        {"hostname": "*.sunstack.org",
         "service": "https://ingress-nginx-controller.ingress-nginx.svc.cluster.local:443",
         "originRequest": {"matchSNItoHost": True}},
        {"service": "http_status:404"},
    ]


def test_deployment_two_pinned_replicas_run_tunnel_id_from_secret():
    dep = _deployment(); pod = dep["spec"]["template"]["spec"]; (c,) = pod["containers"]
    assert dep["metadata"]["namespace"] == "cloudflared" and dep["spec"]["replicas"] == 2
    repo, tag = c["image"].rsplit(":", 1)
    assert repo == "192.168.145.90:5000/docker.io/cloudflare/cloudflared" and tag not in ("", "latest")
    assert "--no-autoupdate" in c["args"] and c["args"][-2:] == ["run", "$(TUNNEL_ID)"]
    assert ["--metrics", "0.0.0.0:2000"] == c["args"][c["args"].index("--metrics"):][:2]
    env = {e["name"]: e for e in c["env"]}
    assert env["TUNNEL_ID"]["valueFrom"]["secretKeyRef"] == {"name": "tunnel-credentials", "key": "tunnel-id"}
    assert c["readinessProbe"]["httpGet"] == {"path": "/ready", "port": 2000}
    assert c["livenessProbe"]["tcpSocket"] == {"port": 2000} and "httpGet" not in c["livenessProbe"]
    assert c["resources"] == {"requests": {"cpu": "10m", "memory": "64Mi"}, "limits": {"memory": "128Mi"}}
    assert pod["imagePullSecrets"] == [{"name": "regcred"}]
    creds = next(v for v in pod["volumes"] if "secret" in v)
    assert creds["secret"] == {"secretName": "tunnel-credentials",
                               "items": [{"key": "credentials.json", "path": "credentials.json"}]}


def test_cloudflared_namespace_is_default_deny():
    assert "cloudflared" in _namespace_names()
    (np,) = _load("k8s/infra/network-policies/cloudflared.yaml")
    assert np["spec"] == {"podSelector": {}, "policyTypes": ["Ingress"]}


def test_tunnel_credentials_externalsecret():
    (es,) = _load("k8s/infra/external-secrets/cloudflared.yaml")
    assert (es["metadata"]["namespace"], es["spec"]["target"]["name"]) == ("cloudflared", "tunnel-credentials")
    assert es["spec"]["dataFrom"] == [{"extract": {"key": "cloudflared/tunnel-credentials"}}]


def test_creds_to_kv_emits_credentials_and_tunnel_id(tmp_path):
    raw = json.dumps({"AccountTag": "a", "TunnelID": "11111111-2222-3333-4444-555555555555", "TunnelSecret": "s"})
    (tmp_path / "c.json").write_text(raw)
    out = json.loads(_run_creds(tmp_path / "c.json").stdout)
    assert out == {"credentials.json": raw, "tunnel-id": "11111111-2222-3333-4444-555555555555"}


def test_creds_to_kv_rejects_incomplete_file(tmp_path):
    (tmp_path / "c.json").write_text(json.dumps({"AccountTag": "a", "TunnelSecret": "s"}))
    res = _run_creds(tmp_path / "c.json")
    assert res.returncode == 2 and res.stdout == "" and "TunnelID" in res.stderr


def test_deploy_tunnel_dry_run_order():
    out = _make_n("deploy-tunnel")
    for s in ("namespaces.yaml", "regcred", "external-secrets/cloudflared.yaml",
              "network-policies/cloudflared.yaml", "infra/cloudflared", "rollout status deployment/cloudflared"):
        assert s in out, s
    assert "checksum/config" in out and "sha256sum" in out
    assert out.index("cloudflared/deployment.yaml") < out.index("checksum/config") < out.index("rollout status")


def test_status_tunnel_reports_ready_and_cert_expiry():
    out = _make_n("status-tunnel")
    assert "/proxy/" not in out
    assert "get pods -n cloudflared" in out and "Registered tunnel connection" in out
    assert "sunstack-wildcard-tls" in out and "-enddate" in out
    assert "renewalTime" in out and "Issuing" in out
    assert "-checkend 1814400" in out
    assert "--tail=200" not in out
