import json
import os
from pathlib import Path
import shutil
import subprocess
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
INGRESS_DIR = K8S_DIR / "infra" / "ingress"
SPECIAL_INGRESSES = {"keycloak-public-ingress", "keycloak-login-ingress", "admin-deny-ingress"}


def _load_ingress_docs():
    files = [
        INGRESS_DIR / "airflow.yaml",
        INGRESS_DIR / "data.yaml",
        INGRESS_DIR / "auth.yaml",
        INGRESS_DIR / "monitoring.yaml",
        INGRESS_DIR / "superset.yaml",
    ]
    docs = []
    for f in files:
        assert f.exists(), f"Ingress file {f} does not exist"
        with open(f) as fp:
            for doc in yaml.safe_load_all(fp):
                if doc and doc.get("kind") == "Ingress" and doc["metadata"]["name"] not in SPECIAL_INGRESSES:
                    docs.append(doc)
    return docs


def test_ingress_hosts_backends():
    docs = _load_ingress_docs()
    assert len(docs) == 8, f"Expected exactly 8 Ingress resources, found {len(docs)}"

    expected = {
        "airflow.sunstack.org": ("airflow", "alpha-airflow-api-server", 8080),
        "flower.sunstack.org": ("airflow", "alpha-airflow-flower", 5555),
        "minio.sunstack.org": ("data", "alpha-data-minio-console", 9001),
        "keycloak.sunstack.org": ("auth", "alpha-auth-keycloak", 80),
        "spark.sunstack.org": ("data", "spark-master", 8080),
        "trino.sunstack.org": ("data", "alpha-data-trino", 8080),
        "grafana.sunstack.org": ("monitoring", "alpha-monitoring-grafana", 80),
        "superset.sunstack.org": ("superset", "superset", 8088),
    }

    found = {}
    for doc in docs:
        assert doc.get("apiVersion") == "networking.k8s.io/v1"
        spec = doc.get("spec", {})
        assert spec.get("ingressClassName") == "nginx"

        ns = doc.get("metadata", {}).get("namespace")
        rules = spec.get("rules", [])
        for rule in rules:
            host = rule.get("host")
            assert host in expected, f"Unexpected host {host}"
            paths = rule.get("http", {}).get("paths", [])
            for p in paths:
                assert p.get("path") == "/"
                assert p.get("pathType") == "Prefix"
                backend_svc = p.get("backend", {}).get("service", {}).get("name")
                backend_port = p.get("backend", {}).get("service", {}).get("port", {}).get("number")
                found[host] = (ns, backend_svc, backend_port)

    assert found == expected


def test_basic_auth_only_on_ui_without_login():
    docs = _load_ingress_docs()
    for doc in docs:
        annotations = doc.get("metadata", {}).get("annotations") or {}
        for k in ("auth-type", "auth-secret", "auth-realm"):
            assert f"nginx.ingress.kubernetes.io/{k}" not in annotations, (doc["metadata"]["name"], k)


def test_superset_ingress_iam_and_timeout():
    docs = [d for d in _load_ingress_docs() if d["metadata"]["name"] == "superset-ingress"]
    assert len(docs) == 1
    ann = docs[0]["metadata"]["annotations"]
    assert ann["nginx.ingress.kubernetes.io/auth-url"] == "http://iam.portal.svc.cluster.local:8000/authz?action=superset:Access"
    assert ann["nginx.ingress.kubernetes.io/auth-signin"] == "https://portal.sunstack.org/gate?rd=$scheme://$host$escaped_request_uri"
    assert ann["nginx.ingress.kubernetes.io/proxy-read-timeout"] == "300"


def test_minio_body_size():
    docs = _load_ingress_docs()
    minio_found = False
    for doc in docs:
        rules = doc.get("spec", {}).get("rules", [])
        for rule in rules:
            if rule.get("host") == "minio.sunstack.org":
                minio_found = True
                annotations = doc.get("metadata", {}).get("annotations") or {}
                assert (
                    str(annotations.get("nginx.ingress.kubernetes.io/proxy-body-size"))
                    == "0"
                )
    assert minio_found


def test_deploy_ingress_dry_run():
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    res = subprocess.run(
        [
            "make",
            "-n",
            "-C",
            str(K8S_DIR),
            "deploy-ingress",
            "UI_BASIC_AUTH_PASSWORD=x",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    out = res.stdout
    assert "airflow.yaml" in out
    assert "data.yaml" in out
    assert "auth.yaml" in out
    assert "infra/external-secrets" in out
    assert "ingress/vault.yaml" in out
    assert "ingress/superset.yaml" in out
    assert "ingress/platform.yaml" not in out


def test_ingress_auth_secret_requires_password():
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    env = os.environ.copy()
    env.pop("UI_BASIC_AUTH_PASSWORD", None)
    res = subprocess.run(
        ["make", "-C", str(K8S_DIR), "ingress-auth-secret", "KUBECTL=true"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert res.returncode != 0, f"Expected failure without UI_BASIC_AUTH_PASSWORD, got {res.returncode}"
    assert "UI_BASIC_AUTH_PASSWORD" in res.stderr


def test_smtp_conn_built_from_smtp_vars(tmp_path):
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    env_file = tmp_path / ".env.smtp"
    env_file.write_text(
        'SHARADAR_API_KEY=sharadar_key\n'
        'AIRFLOW_ADMIN_PASSWORD=admin_pw\n'
        'AIRFLOW_FERNET_KEY=fernet_key\n'
        'AIRFLOW_SECRET_KEY=secret_key\n'
        'SMTP_HOST=smtp.x.com\n'
        'SMTP_PORT=587\n'
        'SMTP_USER=u@x.com\n'
        'SMTP_PASSWORD=\'p"a$ss\'\n'
        'SMTP_FROM=\n'
    )
    init_json = tmp_path / "init.json"
    init_json.write_text('{"root_token": "ROOT-TEST-TOKEN"}')

    argv_log = tmp_path / "mock_argv.log"
    stdin_log = tmp_path / "mock_stdin.log"
    mock_kubectl = tmp_path / "mock_kubectl.py"
    mock_kubectl.write_text(
        f'#!/usr/bin/env python3\n'
        f'import sys\n'
        f'from pathlib import Path\n'
        f'argv_log = Path("{argv_log}")\n'
        f'stdin_log = Path("{stdin_log}")\n'
        f'with open(argv_log, "a") as f:\n'
        f'    f.write(" ".join(sys.argv[1:]) + "\\n")\n'
        f'if not sys.stdin.isatty():\n'
        f'    stdin_data = sys.stdin.read()\n'
        f'    if stdin_data:\n'
        f'        with open(stdin_log, "a") as f:\n'
        f'            f.write(stdin_data + "\\n")\n'
        f'if len(sys.argv) > 1 and sys.argv[1] == "get":\n'
        f'    print("{{}}")\n'
        f'sys.exit(0)\n'
    )
    mock_kubectl.chmod(0o755)

    res = subprocess.run(
        [
            "make",
            "-C",
            str(K8S_DIR),
            "airflow-secret",
            f"ENV_FILE={env_file}",
            f"KUBECTL={mock_kubectl}",
            f"VAULT_INIT_FILE={init_json}",
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"make airflow-secret failed: {res.stderr}\n{res.stdout}"

    found_smtp = False
    for line in stdin_log.read_text().splitlines():
        line = line.strip()
        if "AIRFLOW_CONN_SMTP_DEFAULT" in line:
            start = line.find("{")
            end = line.rfind("}")
            if start != -1 and end != -1:
                try:
                    data_map = json.loads(line[start : end + 1])
                except Exception:
                    continue
                if "AIRFLOW_CONN_SMTP_DEFAULT" in data_map:
                    found_smtp = True
                    raw_val = data_map["AIRFLOW_CONN_SMTP_DEFAULT"]
                    data = json.loads(raw_val)
                    assert data["conn_type"] == "smtp"
                    assert data["host"] == "smtp.x.com"
                    assert data["port"] == 587
                    assert isinstance(data["port"], int)
                    assert data["login"] == "u@x.com"
                    assert data["password"] == 'p"a$ss'
                    assert data["extra"]["from_email"] == "u@x.com"
                    assert data["extra"]["disable_ssl"] is True
                    break
    assert found_smtp, f"AIRFLOW_CONN_SMTP_DEFAULT not found in mock_kubectl stdin:\n{stdin_log.read_text()}"
    assert 'p"a$ss' not in argv_log.read_text()


def test_trino_processes_forwarded_headers():
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    res = subprocess.run(
        ["helm", "template", "alpha-data", "k8s/charts/data", "-n", "data"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    docs = [d for d in yaml.safe_load_all(res.stdout) if d is not None]
    coordinator_cm = next(
        (
            d
            for d in docs
            if d.get("kind") == "ConfigMap"
            and d.get("metadata", {}).get("name") == "alpha-data-trino-coordinator"
        ),
        None,
    )
    assert coordinator_cm is not None, "alpha-data-trino-coordinator ConfigMap not found"
    config_props = coordinator_cm.get("data", {}).get("config.properties", "")
    assert "http-server.process-forwarded=true" in config_props


def test_ingress_auth_secret_writes_shared_vault_path():
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    res = subprocess.run(
        [
            "make",
            "-n",
            "-C",
            str(K8S_DIR),
            "ingress-auth-secret",
            "UI_BASIC_AUTH_PASSWORD=x",
            "VAULT_INIT_FILE=/x.json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    out = res.stdout
    assert out.count("openssl passwd") == 1
    assert "kv-put.sh shared/alpha-ui-basic-auth" in out
    assert "create secret generic alpha-ui-basic-auth" not in out


def test_deploy_ingress_applies_superset_last():
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    out = subprocess.run(["make", "-n", "-C", str(K8S_DIR), "deploy-ingress", "UI_BASIC_AUTH_PASSWORD=x"],
                         capture_output=True, text=True, check=True).stdout
    assert out.index("ingress/gitlab.yaml") < out.index("ingress/superset.yaml")
