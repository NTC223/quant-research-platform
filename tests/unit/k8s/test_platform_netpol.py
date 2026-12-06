import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest
import yaml
from netpol_eval import allowed

REPO_ROOT = Path(__file__).resolve().parents[3]
NS = "platform"


@lru_cache(maxsize=None)
def _policies():
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    res = subprocess.run(
        ["helm", "template", "alpha-platform", "k8s/charts/platform", "-n", NS],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    docs = [d for d in yaml.safe_load_all(res.stdout) if d]
    return tuple(d for d in docs if d.get("kind") == "NetworkPolicy")


INST = {"app.kubernetes.io/instance": "alpha-platform"}
PODS = {
    "frontend": (NS, {**INST, "app.kubernetes.io/name": "frontend"}),
    "api": (NS, {**INST, "app.kubernetes.io/name": "api"}),
    "worker": (NS, {**INST, "app.kubernetes.io/name": "worker"}),
    "postgres": (NS, {**INST, "app.kubernetes.io/name": "postgres"}),
    "redis": (NS, {**INST, "app.kubernetes.io/name": "redis"}),
    "postgres-init": (
        NS,
        {**INST, "app.kubernetes.io/name": "postgres", "app.kubernetes.io/component": "database-init"},
    ),
    "ingress-nginx": (
        "ingress-nginx",
        {"app.kubernetes.io/name": "ingress-nginx", "app.kubernetes.io/component": "controller"},
    ),
    "airflow-scheduler": ("airflow", {"component": "scheduler", "release": "alpha-airflow", "tier": "airflow"}),
    "airflow-worker": ("airflow", {"component": "worker", "release": "alpha-airflow", "tier": "airflow"}),
    "airflow-bootstrap": ("airflow", {"job-name": "airflow-bootstrap"}),
    "keycloak": ("auth", {"app.kubernetes.io/name": "keycloak", "app.kubernetes.io/component": "keycloak"}),
    "oauth2proxy": (
        "auth",
        {"app.kubernetes.io/name": "oauth2proxy", "app.kubernetes.io/component": "authentication-proxy"},
    ),
    "hive-metastore": ("data", {"app.kubernetes.io/name": "hive-metastore", "app.kubernetes.io/component": "metastore"}),
    "hive-schema-init": ("data", {"app.kubernetes.io/name": "hive-metastore", "app.kubernetes.io/component": "init"}),
    "minio": ("data", {"app.kubernetes.io/name": "minio"}),
    "trino": ("data", {"app.kubernetes.io/name": "trino"}),
    "grafana": ("monitoring", {"app.kubernetes.io/name": "grafana"}),
    "superset": (
        "superset",
        {
            "app.kubernetes.io/name": "superset",
            "app.kubernetes.io/instance": "alpha-superset",
            "app.kubernetes.io/component": "web",
        },
    ),
    "vault": ("vault", {"app.kubernetes.io/name": "vault"}),
    "coredns": ("kube-system", {"k8s-app": "kube-dns"}),
    "random-default": ("default", {"app": "debug"}),
}


def _allowed(direction, subject, other, port, proto):
    return allowed(_policies(), PODS, direction, subject, other, port, proto)


def ingress_ok(src, dst, port, proto="TCP"):
    return _allowed("Ingress", dst, src, port, proto)


PG_ALLOWED = [
    "api",
    "worker",
    "postgres-init",
    "airflow-scheduler",
    "airflow-worker",
    "airflow-bootstrap",
    "keycloak",
    "hive-metastore",
    "hive-schema-init",
    "superset",
]
PG_DENIED = ["frontend", "redis", "ingress-nginx", "oauth2proxy", "minio", "trino", "grafana", "vault", "random-default"]

REDIS_ALLOWED = ["api", "worker", "airflow-scheduler", "airflow-worker", "oauth2proxy", "superset"]
REDIS_DENIED = ["frontend", "postgres", "ingress-nginx", "keycloak", "hive-metastore", "minio", "grafana", "random-default"]

API_ALLOWED = ["ingress-nginx", "frontend"]
API_DENIED = ["worker", "postgres", "redis", "airflow-scheduler", "keycloak", "oauth2proxy", "minio", "grafana", "superset", "random-default"]

FE_ALLOWED = ["ingress-nginx", "oauth2proxy"]
FE_DENIED = ["api", "worker", "postgres", "airflow-scheduler", "keycloak", "minio", "grafana", "superset", "random-default"]


@pytest.mark.parametrize("src", PG_ALLOWED)
def test_postgres_allows_legit_clients(src):
    assert ingress_ok(src, "postgres", 5432)


@pytest.mark.parametrize("src", PG_DENIED)
def test_postgres_denies_everyone_else(src):
    assert not ingress_ok(src, "postgres", 5432)


@pytest.mark.parametrize("src", REDIS_ALLOWED)
def test_redis_allows_legit_clients(src):
    assert ingress_ok(src, "redis", 6379)


@pytest.mark.parametrize("src", REDIS_DENIED)
def test_redis_denies_everyone_else(src):
    assert not ingress_ok(src, "redis", 6379)


@pytest.mark.parametrize("src", API_ALLOWED)
def test_api_allows_ingress_and_frontend(src):
    assert ingress_ok(src, "api", 8000)


@pytest.mark.parametrize("src", API_DENIED)
def test_api_denies_everyone_else(src):
    assert not ingress_ok(src, "api", 8000)


@pytest.mark.parametrize("src", FE_ALLOWED)
def test_frontend_allows_ingress_and_oauth2proxy(src):
    assert ingress_ok(src, "frontend", 3000)


@pytest.mark.parametrize("src", FE_DENIED)
def test_frontend_denies_everyone_else(src):
    assert not ingress_ok(src, "frontend", 3000)


@pytest.mark.parametrize("src", ["frontend", "api", "ingress-nginx", "airflow-scheduler"])
def test_worker_has_no_ingress(src):
    assert not ingress_ok(src, "worker", 8080)


def test_allowed_ports_are_exact():
    assert not ingress_ok("api", "postgres", 6379)
    assert not ingress_ok("api", "redis", 5432)
    assert not ingress_ok("ingress-nginx", "api", 5432)


def test_default_deny_declares_policy_types():
    dd = [p for p in _policies() if p["spec"]["podSelector"] == {} and not p["spec"].get("ingress")]
    assert [p["spec"].get("policyTypes") for p in dd] == [["Ingress"]]


def test_every_ingress_rule_names_its_sources():
    bad = [
        p["metadata"]["name"]
        for p in _policies()
        for r in p["spec"].get("ingress") or []
        if not r.get("from")
    ]
    assert bad == []


def egress_ok(src, dst, port, proto="TCP"):
    return _allowed("Egress", src, dst, port, proto)


@pytest.mark.parametrize("dst,port,proto", [("coredns", 53, "UDP"), ("coredns", 53, "TCP"), ("api", 8000, "TCP")])
def test_frontend_egress_allows_dns_and_api(dst, port, proto):
    assert egress_ok("frontend", dst, port, proto)


@pytest.mark.parametrize(
    "dst,port",
    [
        ("postgres", 5432),
        ("redis", 6379),
        ("worker", 8080),
        ("minio", 9000),
        ("hive-metastore", 9083),
        ("vault", 8200),
        ("keycloak", 8080),
        ("airflow-scheduler", 8080),
        ("192.168.145.90", 5000),
        ("8.8.8.8", 443),
    ],
)
def test_frontend_egress_denies_everything_else(dst, port):
    assert not egress_ok("frontend", dst, port, "TCP")


@pytest.mark.parametrize("key", ["allowApiToDatabase", "allowApiToRedis", "allowFrontendToApi"])
def test_rule_without_from_fails_render(key, tmp_path):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    override = tmp_path / "v.yaml"
    override.write_text(
        yaml.safe_dump({"networkPolicies": {key: {"ingress": [{"ports": [{"protocol": "TCP", "port": 1}]}]}}})
    )
    res = subprocess.run(
        ["helm", "template", "alpha-platform", "k8s/charts/platform", "-n", NS, "-f", str(override)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert f"networkPolicies.{key}.ingress[].from là bắt buộc" in res.stderr
