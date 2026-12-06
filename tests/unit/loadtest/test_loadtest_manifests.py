import re
import sys
from pathlib import Path
from string import Template

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "tests/unit/k8s"))

from netpol_eval import allowed  # noqa: E402

K8S_DIR = REPO_ROOT / "loadtest/k8s"
JOB_TEXT = (K8S_DIR / "job.yaml").read_text() if (K8S_DIR / "job.yaml").exists() else ""

PLATFORM_DEFAULT_DENY = {
    "kind": "NetworkPolicy",
    "metadata": {"name": "default-deny", "namespace": "platform"},
    "spec": {"podSelector": {}, "policyTypes": ["Ingress"]},
}


def _docs(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def _policies():
    return (
        [PLATFORM_DEFAULT_DENY]
        + _docs(REPO_ROOT / "k8s/infra/network-policies/auth.yaml")
        + _docs(K8S_DIR / "netpol.yaml")
    )


PODS = {
    "k6": ("loadtest", {"app.kubernetes.io/name": "k6-loadtest"}),
    "stray": ("loadtest", {"app.kubernetes.io/name": "other"}),
    "data-pod": ("data", {"app.kubernetes.io/name": "k6-loadtest"}),
    "api": ("platform", {"app.kubernetes.io/instance": "alpha-platform", "app.kubernetes.io/name": "api"}),
    "postgres": ("platform", {"app.kubernetes.io/name": "postgres"}),
    "keycloak": ("auth", {"app.kubernetes.io/name": "keycloak"}),
}

JOB_VARS = {"JOB_NAME", "K6_IMAGE", "K6_SCRIPT", "TARGET_URL", "TARGET_HOST", "USERS", "RATES", "STEP_SECONDS",
            "MAX_VUS", "COLDSTART_RPS", "EXCLUDE_ENDPOINTS", "E2E_LEVELS", "E2E_STAGE_SECONDS",
            "ACTIVE_DEADLINE_SECONDS"}


def _render_job():
    return yaml.safe_load(Template(JOB_TEXT).substitute({v: "1" for v in JOB_VARS}))


def test_k6_reaches_api_and_keycloak():
    pol = _policies()
    assert allowed(pol, PODS, "Ingress", "api", "k6", 8000)
    assert allowed(pol, PODS, "Ingress", "keycloak", "k6", 8080)


def test_only_k6_pod_in_loadtest_ns_is_opened():
    pol = _policies()
    assert not allowed(pol, PODS, "Ingress", "api", "stray", 8000)
    assert not allowed(pol, PODS, "Ingress", "api", "data-pod", 8000)


def test_k6_does_not_reach_postgres():
    assert not allowed(_policies(), PODS, "Ingress", "postgres", "k6", 5432)


def test_job_pinned_to_master_2_3_with_limits():
    job = _render_job()
    spec = job["spec"]["template"]["spec"]
    term = spec["affinity"]["nodeAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]["nodeSelectorTerms"][0]
    expr = term["matchExpressions"][0]
    assert (expr["key"], expr["operator"], sorted(expr["values"])) == (
        "kubernetes.io/hostname", "In", ["k8s-worker-1", "k8s-worker-2"])
    assert spec["containers"][0]["resources"]["limits"] == {"cpu": "1", "memory": "1Gi"}
    assert spec["restartPolicy"] == "Never" and job["spec"]["backoffLimit"] == 0
    assert job["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/name"] == "k6-loadtest"


def test_job_template_has_no_unknown_vars():
    assert set(re.findall(r"\$\{(\w+)\}", JOB_TEXT)) == JOB_VARS
