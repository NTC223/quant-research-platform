import os
import subprocess
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"


@pytest.fixture
def mock_env_file(tmp_path):
    env_file = tmp_path / ".env"
    content = (
        "SHARADAR_API_KEY=s\n"
        "AIRFLOW_ADMIN_PASSWORD=p\n"
        "AIRFLOW_FERNET_KEY=k\n"
        "AIRFLOW_SECRET_KEY=s\n"
        "POSTGRES_USER=alpha\n"
        "POSTGRES_PASSWORD=pw\n"
        "POSTGRES_DB=alpha_app\n"
    )
    env_file.write_text(content)
    return env_file


def test_build_spark_k8s():
    res = subprocess.run(
        ["make", "-n", "-C", str(K8S_DIR), "docker-build-spark-k8s"],
        capture_output=True,
        text=True,
        check=True,
    )
    out = res.stdout
    assert "-f ../infra/spark/Dockerfile.k8s" in out
    assert "--build-arg BASE_IMAGE=192.168.145.90:5000/alpha-lakehouse/spark:local" in out
    assert "192.168.145.90:5000/alpha-lakehouse/spark-k8s:local" in out
    assert " .." in out or out.strip().endswith("..")


def test_build_airflow_k8s():
    res = subprocess.run(
        ["make", "-n", "-C", str(K8S_DIR), "docker-build-airflow-k8s"],
        capture_output=True,
        text=True,
        check=True,
    )
    out = res.stdout
    assert "-f ../infra/airflow/Dockerfile.k8s" in out
    assert "--build-arg BASE_IMAGE=192.168.145.90:5000/alpha-lakehouse/airflow:3.3.1-python3.11" in out
    assert "192.168.145.90:5000/alpha-lakehouse/airflow-k8s:3.3.1-python3.11" in out
    assert " .." in out or out.strip().endswith("..")


def test_airflow_db_init():
    res = subprocess.run(
        ["make", "-n", "-C", str(K8S_DIR), "airflow-db-init"],
        capture_output=True,
        text=True,
        check=True,
    )
    out = res.stdout
    assert "exec" in out
    assert "postgres-0" in out
    assert "CREATE DATABASE alpha_airflow" in out
    assert r"\gexec" in out
    assert "-d postgres" in out


def test_deploy_airflow_order(mock_env_file):
    res = subprocess.run(
        [
            "make",
            "-n",
            "-C",
            str(K8S_DIR),
            "deploy-airflow",
            f"ENV_FILE={mock_env_file}",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    out = res.stdout
    assert "--set image.tag=" not in out

    tokens = [
        "CREATE DATABASE alpha_airflow",
        "infra/external-secrets",
        "service-aliases.yaml",
        "pv.yaml",
        "rbac-spark-exec.yaml",
        "helm upgrade --install alpha-airflow",
        "values-override.yaml",
        "--wait",
        "delete job airflow-bootstrap --ignore-not-found",
        "bootstrap-job.yaml",
        "wait --for=condition=complete job/airflow-bootstrap",
    ]
    for t in tokens:
        assert t in out, f"Token '{t}' missing in make -n deploy-airflow output"

    order_tokens = [
        "CREATE DATABASE alpha_airflow",
        "infra/external-secrets",
        "service-aliases.yaml",
        "pv.yaml",
        "rbac-spark-exec.yaml",
        "helm upgrade --install alpha-airflow",
        "delete job airflow-bootstrap --ignore-not-found",
        "bootstrap-job.yaml",
        "wait --for=condition=complete job/airflow-bootstrap",
    ]
    last_idx = -1
    for token in order_tokens:
        idx = out.find(token)
        assert idx != -1, f"Token '{token}' not found"
        assert idx > last_idx, f"Token '{token}' found at index {idx}, expected after {last_idx}"
        last_idx = idx


def test_airflow_secret_targets_vault_not_kubectl(mock_env_file):
    res = subprocess.run(
        [
            "make",
            "-n",
            "-C",
            str(K8S_DIR),
            "airflow-secret",
            f"ENV_FILE={mock_env_file}",
            "VAULT_INIT_FILE=/x.json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    out = res.stdout
    assert "create secret generic airflow-" not in out
    assert "kv-put.sh airflow/airflow-runtime-env" in out
    assert "kv-put.sh airflow/airflow-fernet-key" in out
    assert "kv-put.sh airflow/airflow-api-secret" in out
    assert "kv-put.sh airflow/airflow-jwt-secret" in out


def test_airflow_secret_fails_without_required(tmp_path, monkeypatch):
    monkeypatch.delenv("SHARADAR_API_KEY", raising=False)
    env_file = tmp_path / ".env.missing_sharadar"
    env_file.write_text(
        "AIRFLOW_ADMIN_PASSWORD=p\n"
        "AIRFLOW_FERNET_KEY=k\n"
        "AIRFLOW_SECRET_KEY=s\n"
        "POSTGRES_USER=alpha\n"
        "POSTGRES_PASSWORD=pw\n"
        "POSTGRES_DB=alpha_app\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "SHARADAR_API_KEY"}
    res = subprocess.run(
        [
            "make",
            "-C",
            str(K8S_DIR),
            "airflow-secret",
            f"ENV_FILE={env_file}",
            "KUBECTL=true",
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert res.returncode != 0, f"Expected non-zero exit code, got {res.returncode}"
    assert "SHARADAR_API_KEY" in res.stderr


def test_airflow_secret_missing_env_file():
    res = subprocess.run(
        [
            "make",
            "-C",
            str(K8S_DIR),
            "airflow-secret",
            "ENV_FILE=/nonexistent",
            "KUBECTL=true",
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0, f"Expected non-zero exit code, got {res.returncode}"
    assert "/nonexistent" in res.stderr


def test_pf_targets():
    res_web = subprocess.run(
        ["make", "-n", "-C", str(K8S_DIR), "pf-airflow-web"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "svc/alpha-airflow-api-server" in res_web.stdout

    res_spark = subprocess.run(
        ["make", "-n", "-C", str(K8S_DIR), "pf-spark-master"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "svc/spark-master" in res_spark.stdout
    assert "8082:8080" in res_spark.stdout
    assert "-n data" in res_spark.stdout


def _make_n(target):
    return subprocess.run(["make", "-n", "-C", str(K8S_DIR), target], capture_output=True, text=True, check=True).stdout


def test_deploy_superset_target():
    out = _make_n("deploy-superset")
    wake = out.index("lakehouse_power wake trino")
    eso = out.index("infra/external-secrets/superset.yaml")
    helm = out.index("upgrade --install alpha-superset")
    assert wake < helm and eso < helm
    assert "charts/superset" in out and "--namespace superset" in out or "-n superset" in out
    assert "--wait --timeout 25m" in out
    assert "lakehouse_power reap" not in out
    assert "secret regcred" in out
    assert "network-policies/superset.yaml" in out
