import re
import shutil
import subprocess
from pathlib import Path

import pytest
import tomllib
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
MCP_DIR = K8S_DIR / "infra" / "kubernetes-mcp"
OIDC_SCRIPT = MCP_DIR / "apiserver-oidc.sh"
NS = "mcp-system"
GROUP = "oidc:k8s-mcp-users"


def _docs(path: Path) -> list[dict]:
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def _all() -> list[dict]:
    return [d for f in sorted(MCP_DIR.glob("*.yaml")) for d in _docs(f)]


def _one(kind: str, name: str | None = None) -> dict:
    (d,) = [d for d in _all() if d["kind"] == kind and (name is None or d["metadata"]["name"] == name)]
    return d


def _config() -> dict:
    return tomllib.loads(_one("ConfigMap")["data"]["config.toml"])


def _make_n(target: str, *extra: str) -> str:
    if shutil.which("make") is None:
        pytest.skip("make binary not found")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target, *extra], capture_output=True, text=True, check=True)
    return res.stdout


def test_namespace_declared():
    assert NS in {d["metadata"]["name"] for d in _docs(K8S_DIR / "infra" / "namespaces.yaml")}
    assert all(d["metadata"]["namespace"] == NS for d in _all() if d["kind"] not in ("ClusterRole", "ClusterRoleBinding"))


def test_server_is_read_only_and_hides_secrets():
    c = _config()
    assert c["read_only"] is True
    assert c["toolsets"] == ["core", "config"]
    assert {"group": "", "version": "v1", "kind": "Secret"} in c["denied_resources"]


def test_passthrough_with_keycloak_internal():
    c = _config()
    assert c["cluster_provider_strategy"] == "in-cluster"
    assert c["cluster_auth_mode"] == "passthrough"
    assert c["require_oauth"] is True
    assert c["authorization_url"] == "https://login.sunstack.org/realms/internal"
    assert c["oauth_audience"] == "kubernetes-mcp"
    assert c["server_url"] == "https://mcp.sunstack.org"
    assert c["disable_dynamic_client_registration"] is True


def _bindings_for(kind: str, name: str) -> set[str]:
    return {b["roleRef"]["name"] for b in _all() if b["kind"] == "ClusterRoleBinding"
            and any(s["kind"] == kind and s["name"] == name for s in b["subjects"])}


def test_group_gets_view_plus_cluster_read_only():
    assert _bindings_for("Group", GROUP) == {"view", "kubernetes-mcp-server-cluster-read"}
    rules = _one("ClusterRole", "kubernetes-mcp-server-cluster-read")["rules"]
    verbs = {v for r in rules for v in r["verbs"]}
    assert verbs <= {"get", "list", "watch"}
    assert not [r for r in rules if "secrets" in r["resources"] or "*" in r["resources"]]


def test_service_account_only_reads():
    assert _bindings_for("ServiceAccount", "kubernetes-mcp-server") == {"view", "kubernetes-mcp-server-cluster-read"}


def test_deployment_pinned_to_lan_and_reaches_keycloak_via_lb():
    spec = _one("Deployment")["spec"]["template"]["spec"]
    assert spec["nodeSelector"] == {"alpha.sunstack.org/site": "lan"}
    assert spec["hostAliases"] == [{"ip": "192.168.145.93", "hostnames": ["login.sunstack.org"]}]
    assert spec["serviceAccountName"] == "kubernetes-mcp-server"
    (ctr,) = spec["containers"]
    assert ctr["securityContext"]["readOnlyRootFilesystem"] is True
    assert ctr["securityContext"]["allowPrivilegeEscalation"] is False


def test_image_from_local_registry_matches_makefile_version():
    (ctr,) = _one("Deployment")["spec"]["template"]["spec"]["containers"]
    m = re.fullmatch(r"192\.168\.145\.90:5000/quay\.io/containers/kubernetes_mcp_server:(v[\d.]+)", ctr["image"])
    assert m, ctr["image"]
    assert f"KUBERNETES_MCP_VERSION ?= {m.group(1)}" in (K8S_DIR / "Makefile").read_text()


def _ingress() -> dict:
    (d,) = [d for d in _docs(K8S_DIR / "infra" / "ingress" / "kubernetes-mcp.yaml") if d["kind"] == "Ingress"]
    return d


def test_ingress_bearer_only_no_iam_gate_long_timeouts():
    ing = _ingress()
    (rule,) = ing["spec"]["rules"]
    assert rule["host"] == "mcp.sunstack.org"
    ann = ing["metadata"]["annotations"]
    assert not [k for k in ann if k.endswith("/auth-url")]
    assert ann["nginx.ingress.kubernetes.io/proxy-read-timeout"] == "3600"
    assert ann["nginx.ingress.kubernetes.io/proxy-buffering"] == "off"


def test_hosts_and_verify_access_cover_mcp():
    assert re.search(r"^192\.168\.145\.93 mcp\.sunstack\.org$", (K8S_DIR / "hosts").read_text(), re.M)
    loop = re.search(r"^for h in (.*); do$", (K8S_DIR / "infra/cloudflared/verify-access.sh").read_text(), re.M)
    assert "mcp" in loop.group(1).split()


def test_netpol_only_ingress_nginx_reaches_server_default_deny_last():
    docs = _docs(K8S_DIR / "infra" / "network-policies" / f"{NS}.yaml")
    assert docs[-1]["metadata"]["name"] == "default-deny" and docs[-1]["spec"] == {"podSelector": {}, "policyTypes": ["Ingress"]}
    (allow,) = [d for d in docs if d["metadata"]["name"] == "allow-ingress-nginx"]
    (rule,) = allow["spec"]["ingress"]
    assert rule["ports"] == [{"protocol": "TCP", "port": 8080}]
    (src,) = rule["from"]
    assert src["namespaceSelector"] == {"matchLabels": {"kubernetes.io/metadata.name": "ingress-nginx"}}


def test_deploy_target_applies_everything_and_rolls_on_config_change():
    out = _make_n("deploy-kubernetes-mcp")
    for f in ("namespaces.yaml", "kubernetes-mcp/rbac.yaml", "kubernetes-mcp/config.yaml", "kubernetes-mcp/deployment.yaml",
              "network-policies/mcp-system.yaml", "ingress/kubernetes-mcp.yaml"):
        assert f in out, f
    assert "get secret regcred -n platform" in out and "apply -n mcp-system" in out
    assert "checksum/config" in out
    assert "rollout status deployment/kubernetes-mcp-server" in out


def test_mirror_target_pushes_pinned_image():
    out = _make_n("mirror-kubernetes-mcp-image", "DOCKER_BIN=true")
    assert "push ${REGISTRY_PUSH}/quay.io/containers/kubernetes_mcp_server:v0.0.69" in out
    assert re.search(r"^docker tag \S+ \$\{REGISTRY\}/quay\.io/containers/kubernetes_mcp_server:v0\.0\.69$", out, re.M)


def _insert_block() -> str:
    text = OIDC_SCRIPT.read_text()
    m = re.search(r"python3 - \"\$MANIFEST\" \"\$NEW\" <<'EOF'\n(.*?)\nEOF\n", text, re.S)
    assert m, "không tìm thấy khối python chèn cờ"
    return m.group(1)


MANIFEST = """apiVersion: v1
kind: Pod
metadata:
  name: kube-apiserver
  namespace: kube-system
spec:
  containers:
  - command:
    - kube-apiserver
    - --advertise-address=100.120.166.113
    - --secure-port=6443
    image: registry.k8s.io/kube-apiserver:v1.30.14
    name: kube-apiserver
  hostNetwork: true
"""


def test_oidc_flags_stay_strings_in_yaml(tmp_path):
    src, dst = tmp_path / "in.yaml", tmp_path / "out.yaml"
    src.write_text(MANIFEST)
    subprocess.run(["python3", "-", str(src), str(dst)], input=_insert_block(), text=True, check=True, capture_output=True)
    cmd = yaml.safe_load(dst.read_text())["spec"]["containers"][0]["command"]
    assert all(isinstance(c, str) for c in cmd), cmd
    assert cmd[:7] == [
        "kube-apiserver",
        "--oidc-issuer-url=https://login.sunstack.org/realms/internal",
        "--oidc-client-id=kubernetes-mcp",
        "--oidc-username-claim=preferred_username",
        "--oidc-username-prefix=oidc:",
        "--oidc-groups-claim=groups",
        "--oidc-groups-prefix=oidc:",
    ]


def test_oidc_script_validates_before_touching_manifest():
    text = OIDC_SCRIPT.read_text()
    assert text.index("--dry-run=server") < text.index('cp "$NEW" "$MANIFEST"')
    assert "mktemp /root/" in text and "BACKUP=/root/" in text
    assert 'cp -p "$BACKUP" "$MANIFEST"' in text


def test_oidc_flags_persisted_in_kubeadm_config_doc():
    assert "kubeadm-config" in OIDC_SCRIPT.read_text()
