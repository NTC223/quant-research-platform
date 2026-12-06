import subprocess
import tomllib
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
PREPROD = K8S_DIR / "infra" / "preprod"


def _docs(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def test_preprod_rbac_scoped():
    docs = _docs(PREPROD / "rbac.yaml")
    assert not [d for d in docs if d["kind"] == "ClusterRoleBinding"]
    for rb in (d for d in docs if d["kind"] == "RoleBinding"):
        assert rb["metadata"]["namespace"] in ("platform", "portal")
        assert rb["roleRef"]["name"] in ("edit", "ci-deployer-rbac")
    roles = [d for d in docs if d["kind"] == "Role" and d["metadata"]["name"] == "ci-deployer-rbac"]
    assert [r["metadata"]["namespace"] for r in roles] == ["platform"]
    for r in roles:
        for rule in r["rules"]:
            assert "*" not in rule["verbs"] and "*" not in rule["resources"]
    sec = next(d for d in docs if d["kind"] == "Secret")
    assert sec["type"] == "kubernetes.io/service-account-token"
    assert sec["metadata"]["annotations"]["kubernetes.io/service-account.name"] == "ci-deployer"


def test_k3s_pinned_and_no_traefik():
    s = (PREPROD / "install-k3s.sh").read_text()
    for needle in ("v1.30.14+k3s1", "--disable traefik", "--tls-san", "192.168.145.105",
                   "--write-kubeconfig-mode 600", "set -euo pipefail", "/etc/rancher/k3s/registry-ca.crt"):
        assert needle in s, needle


def test_registries_uses_ca_not_insecure():
    s = (PREPROD / "registries.yaml.tpl").read_text()
    assert "192.168.145.90:5000" in s and "ca_file" in s
    assert "insecure_skip_verify: true" not in s
    assert yaml.safe_load(s)["configs"]["192.168.145.90:5000"]["tls"]["ca_file"]


def test_ingress_values_hostport_not_hostnetwork():
    c = yaml.safe_load((PREPROD / "ingress-values.yaml").read_text())["controller"]
    assert c["kind"] == "DaemonSet" and c["service"]["type"] == "ClusterIP"
    assert c["hostPort"]["enabled"] is True and c["hostPort"]["ports"]["http"] == 80
    assert not c.get("hostNetwork")


def test_kubeconfig_es_and_mount():
    es = next(d for d in _docs(K8S_DIR / "infra" / "external-secrets" / "gitlab-runner.yaml")
              if d["metadata"]["name"] == "preprod-kubeconfig")
    assert es["metadata"]["namespace"] == "ci-deploy"
    ref = es["spec"]["data"][0]
    assert ref["secretKey"] == "kubeconfig"
    assert ref["remoteRef"]["key"] == "gitlab-runner/preprod-kubeconfig"
    values = yaml.safe_load((K8S_DIR / "charts" / "gitlab-runner" / "values-deploy.yaml").read_text())
    cfg = tomllib.loads(values["runners"]["config"])
    vols = cfg["runners"][0]["kubernetes"]["volumes"]["secret"]
    v = next(v for v in vols if v["name"] == "preprod-kubeconfig")
    assert v["mount_path"] == "/preprod" and v["read_only"] is True


def test_makefile_preprod_targets():
    def dry(t):
        r = subprocess.run(["make", "-n", "-C", str(K8S_DIR), t], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout
    out = dry("preprod-kubeconfig-secret")
    assert "mk-kubeconfig.sh |" in out and "gitlab-runner/preprod-kubeconfig" in out
    assert "echo" not in out and "cat " not in out
    assert "v1.30.14" not in dry("preprod-bootstrap") and "ingress-values.yaml" in dry("preprod-bootstrap")
    k = dry("preprod-k3s")
    assert "scp" in k and "install-k3s.sh" in k and "registry-ca.crt" in k
