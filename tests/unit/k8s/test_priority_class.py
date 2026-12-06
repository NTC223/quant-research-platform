from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
CHARTS = K8S_DIR / "charts"
PC_FILE = K8S_DIR / "infra" / "priority-classes.yaml"
CLASS = "alpha-critical"


def _render(release: str, chart: str, ns: str, *args: str) -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = ["helm", "template", release, str(CHARTS / chart), "-n", ns, *args]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _pod_spec(docs: list[dict], kind: str, name: str) -> dict:
    (d,) = [d for d in docs if d.get("kind") == kind and d["metadata"]["name"] == name]
    return d["spec"]["template"]["spec"]


def test_priority_class_manifest():
    docs = [d for d in yaml.safe_load_all(PC_FILE.read_text()) if d]
    (pc,) = docs
    assert pc["kind"] == "PriorityClass" and pc["metadata"]["name"] == CLASS
    assert pc["value"] == 1000000
    assert pc["value"] < 2000000000
    assert pc["preemptionPolicy"] == "Never"
    assert pc.get("globalDefault", False) is False


def test_setup_infra_applies_priority_classes():
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), "setup-infra"],
                         capture_output=True, text=True, check=True)
    assert "priority-classes.yaml" in res.stdout


CASES = [
    (("ingress-nginx", "ingress-nginx", "ingress-nginx",
      "-f", str(CHARTS / "ingress-nginx/values.yaml"), "-f", str(CHARTS / "ingress-nginx/values-override.yaml")),
     "Deployment", "ingress-nginx-controller"),
    (("alpha-auth", "auth", "auth"), "Deployment", "alpha-auth-oauth2proxy"),
    (("alpha-auth", "auth", "auth"), "Deployment", "alpha-auth-oauth2proxyinternal"),
    (("alpha-auth", "auth", "auth"), "StatefulSet", "alpha-auth-keycloak"),
    (("portal", "portal", "portal", "--set", "iam.image.tag=t", "--set", "portal.image.tag=t"), "Deployment", "iam"),
    (("alpha-platform", "platform", "platform", "--set", "database.enabled=true", "--set", "database.init.enabled=true"),
     "StatefulSet", "postgres"),
    (("alpha-platform", "platform", "platform", "--set", "database.enabled=true", "--set", "database.init.enabled=true"),
     "StatefulSet", "redis"),
    (("vault", "vault", "vault", "-f", str(CHARTS / "vault/values-override.yaml")), "StatefulSet", "vault"),
    (("alpha-data", "data", "data"), "Deployment", "alpha-data-minio"),
]


@pytest.mark.parametrize("args,kind,name", CASES, ids=[c[2] for c in CASES])
def test_critical_workloads_use_priority_class(args, kind, name):
    assert _pod_spec(_render(*args), kind, name).get("priorityClassName") == CLASS


def test_cloudflared_uses_priority_class():
    docs = [d for d in yaml.safe_load_all((K8S_DIR / "infra/cloudflared/deployment.yaml").read_text()) if d]
    dep = next(d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "cloudflared")
    assert dep["spec"]["template"]["spec"].get("priorityClassName") == CLASS
