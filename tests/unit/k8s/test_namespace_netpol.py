import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from netpol_eval import allowed

REPO_ROOT = Path(__file__).resolve().parents[3]
NP_DIR = REPO_ROOT / "k8s/infra/network-policies"
NAMESPACES = ["data", "vault", "auth", "airflow", "monitoring", "superset"]


def _load():
    docs = []
    for ns in NAMESPACES:
        f = NP_DIR / f"{ns}.yaml"
        docs += [d for d in yaml.safe_load_all(f.read_text()) if d]
    return docs


POLICIES = _load() if NP_DIR.is_dir() else []

PODS = {
    "frontend": ("platform", {"app.kubernetes.io/name": "frontend"}),
    "api": ("platform", {"app.kubernetes.io/name": "api"}),
    "worker": ("platform", {"app.kubernetes.io/name": "worker"}),
    "ingress-nginx": (
        "ingress-nginx",
        {"app.kubernetes.io/name": "ingress-nginx", "app.kubernetes.io/component": "controller"},
    ),
    "minio": ("data", {"app": "minio", "release": "alpha-data"}),
    "hive-metastore": ("data", {"app.kubernetes.io/name": "hive-metastore", "app.kubernetes.io/component": "metastore"}),
    "trino": ("data", {"app.kubernetes.io/name": "trino", "app.kubernetes.io/component": "coordinator"}),
    "trino-worker": ("data", {"app.kubernetes.io/name": "trino", "app.kubernetes.io/component": "worker"}),
    "spark-master": ("data", {"app.kubernetes.io/name": "spark-master"}),
    "spark-worker": ("data", {"app.kubernetes.io/name": "spark-worker"}),
    "spark-thriftserver": ("data", {"app.kubernetes.io/name": "spark-thriftserver"}),
    "strimzi-operator": ("data", {"name": "strimzi-cluster-operator", "strimzi.io/kind": "cluster-operator"}),
    "vault": ("vault", {"app.kubernetes.io/name": "vault", "component": "server"}),
    "eso": ("external-secrets", {"app.kubernetes.io/name": "external-secrets"}),
    "keycloak": ("auth", {"app.kubernetes.io/name": "keycloak", "app.kubernetes.io/component": "keycloak"}),
    "oauth2proxy": ("auth", {"app.kubernetes.io/name": "oauth2proxy"}),
    "airflow-api-server": ("airflow", {"component": "api-server", "release": "alpha-airflow", "tier": "airflow"}),
    "airflow-scheduler": ("airflow", {"component": "scheduler", "release": "alpha-airflow", "tier": "airflow"}),
    "airflow-worker": ("airflow", {"component": "worker", "release": "alpha-airflow", "tier": "airflow"}),
    "airflow-flower": ("airflow", {"component": "flower", "release": "alpha-airflow", "tier": "airflow"}),
    "dbt-job": ("airflow", {"job-name": "dbt-adhoc"}),
    "grafana": ("monitoring", {"app.kubernetes.io/name": "grafana"}),
    "prometheus": ("monitoring", {"app.kubernetes.io/name": "prometheus"}),
    "kube-state-metrics": ("monitoring", {"app.kubernetes.io/name": "kube-state-metrics"}),
    "prom-operator": ("monitoring", {"app": "kube-prometheus-stack-operator"}),
    "superset": (
        "superset",
        {
            "app.kubernetes.io/name": "superset",
            "app.kubernetes.io/instance": "alpha-superset",
            "app.kubernetes.io/component": "web",
        },
    ),
    "random-default": ("default", {"app": "debug"}),
}


def ok(src, dst, port):
    return allowed(POLICIES, PODS, "Ingress", dst, src, port)


ALLOWED = [
    ("trino", "hive-metastore", 9083),
    ("trino-worker", "trino", 8080),
    ("spark-worker", "spark-master", 7077),
    ("spark-master", "spark-worker", 41234),
    ("spark-worker", "spark-thriftserver", 37000),
    ("spark-thriftserver", "minio", 9000),
    ("strimzi-operator", "minio", 9000),
    ("api", "minio", 9000),
    ("worker", "minio", 9000),
    ("worker", "hive-metastore", 9083),
    ("airflow-worker", "minio", 9000),
    ("airflow-worker", "hive-metastore", 9083),
    ("airflow-worker", "trino", 8080),
    ("airflow-scheduler", "trino", 8080),
    ("dbt-job", "spark-thriftserver", 10000),
    ("airflow-worker", "spark-master", 7077),
    ("airflow-worker", "spark-master", 8080),
    ("ingress-nginx", "minio", 9001),
    ("ingress-nginx", "trino", 8080),
    ("ingress-nginx", "spark-master", 8080),
    ("superset", "trino", 8080),
    ("eso", "vault", 8200),
    ("ingress-nginx", "vault", 8200),
    ("vault", "vault", 8201),
    ("ingress-nginx", "keycloak", 8080),
    ("api", "keycloak", 8080),
    ("oauth2proxy", "keycloak", 8080),
    ("keycloak", "keycloak", 7800),
    ("ingress-nginx", "oauth2proxy", 4180),
    ("ingress-nginx", "airflow-api-server", 8080),
    ("ingress-nginx", "airflow-flower", 5555),
    ("airflow-worker", "airflow-api-server", 8080),
    ("airflow-scheduler", "airflow-api-server", 8080),
    ("airflow-api-server", "airflow-worker", 8793),
    ("ingress-nginx", "grafana", 3000),
    ("grafana", "prometheus", 9090),
    ("prometheus", "kube-state-metrics", 8080),
    ("prometheus", "prom-operator", 8080),
    ("ingress-nginx", "superset", 8088),
]

DENIED = [
    ("frontend", "minio", 9000),
    ("api", "hive-metastore", 9083),
    ("api", "trino", 8080),
    ("airflow-worker", "minio", 9001),
    ("airflow-worker", "spark-worker", 8081),
    ("ingress-nginx", "minio", 9000),
    ("ingress-nginx", "hive-metastore", 9083),
    ("keycloak", "minio", 9000),
    ("grafana", "trino", 8080),
    ("vault", "minio", 9000),
    ("random-default", "minio", 9000),
    ("random-default", "spark-thriftserver", 10000),
    ("superset", "minio", 9000),
    ("superset", "hive-metastore", 9083),
    ("superset", "spark-thriftserver", 10000),
    ("airflow-worker", "vault", 8200),
    ("api", "vault", 8200),
    ("worker", "vault", 8200),
    ("grafana", "vault", 8200),
    ("keycloak", "vault", 8200),
    ("minio", "vault", 8200),
    ("ingress-nginx", "vault", 8201),
    ("random-default", "vault", 8200),
    ("frontend", "keycloak", 8080),
    ("worker", "keycloak", 8080),
    ("airflow-worker", "keycloak", 8080),
    ("minio", "keycloak", 8080),
    ("ingress-nginx", "keycloak", 7800),
    ("api", "oauth2proxy", 4180),
    ("grafana", "oauth2proxy", 4180),
    ("random-default", "keycloak", 8080),
    ("frontend", "airflow-api-server", 8080),
    ("api", "airflow-api-server", 8080),
    ("minio", "airflow-api-server", 8080),
    ("spark-master", "airflow-worker", 8793),
    ("keycloak", "airflow-flower", 5555),
    ("ingress-nginx", "airflow-worker", 8793),
    ("random-default", "airflow-api-server", 8080),
    ("frontend", "prometheus", 9090),
    ("airflow-worker", "grafana", 3000),
    ("api", "prometheus", 9090),
    ("ingress-nginx", "prometheus", 9090),
    ("random-default", "grafana", 3000),
    ("random-default", "superset", 8088),
    ("grafana", "superset", 8088),
    ("airflow-worker", "superset", 8088),
    ("trino", "superset", 8088),
    ("ingress-nginx", "superset", 8089),
]


def _id(t):
    return f"{t[0]}->{t[1]}:{t[2]}"


@pytest.mark.parametrize("src,dst,port", ALLOWED, ids=[_id(t) for t in ALLOWED])
def test_legit_flows_allowed(src, dst, port):
    assert ok(src, dst, port)


@pytest.mark.parametrize("src,dst,port", DENIED, ids=[_id(t) for t in DENIED])
def test_other_flows_denied(src, dst, port):
    assert not ok(src, dst, port)


@pytest.mark.parametrize("ns", NAMESPACES)
def test_each_namespace_has_ingress_default_deny(ns):
    dd = [
        p
        for p in POLICIES
        if p["metadata"]["namespace"] == ns
        and p["spec"]["podSelector"] == {}
        and not p["spec"].get("ingress")
    ]
    assert [p["spec"].get("policyTypes") for p in dd] == [["Ingress"]]


def test_every_ingress_rule_names_its_sources():
    bad = [p["metadata"]["name"] for p in POLICIES for r in p["spec"].get("ingress") or [] if not r.get("from")]
    assert bad == []


def test_no_egress_restriction_added():
    assert [p["metadata"]["name"] for p in POLICIES if "Egress" in (p["spec"].get("policyTypes") or [])] == []


def test_keycloak_chart_policy_disabled():
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    res = subprocess.run(
        ["helm", "template", "alpha-auth", "k8s/charts/auth", "-n", "auth"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    kinds = [(d["kind"], d["metadata"]["name"]) for d in yaml.safe_load_all(res.stdout) if d]
    assert [k for k in kinds if k[0] == "NetworkPolicy"] == []


@pytest.mark.parametrize(
    "target,ns",
    [
        ("deploy-data", "data"),
        ("deploy-vault", "vault"),
        ("deploy-auth", "auth"),
        ("deploy-airflow", "airflow"),
        ("deploy-monitoring", "monitoring"),
        ("deploy-superset", "superset"),
    ],
)
def test_deploy_target_applies_policies(target, ns):
    text = (REPO_ROOT / "k8s/Makefile").read_text()
    body = text.split(f"\n{target}:", 1)[1].split("\n\n", 1)[0]
    assert f"$(INFRA_DIR)/network-policies/{ns}.yaml" in body
