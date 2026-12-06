from pathlib import Path
SPARK = Path("infra/spark/Dockerfile.k8s").read_text()
AF = Path("infra/airflow/Dockerfile.k8s").read_text()

def test_spark_base_and_copies():
    assert "ARG BASE_IMAGE=192.168.145.90:5000/alpha-lakehouse/spark:local" in SPARK
    assert "FROM ${BASE_IMAGE}" in SPARK
    for d in ("pipelines", "packages", "configs", "contracts"):
        assert f"COPY {d}" in SPARK and f"/workspace/{d}" in SPARK
    assert "chmod -R a+rX /workspace" in SPARK
    assert "/workspace/artifacts/run-manifests" in SPARK

def test_airflow_base_kubectl_and_copies():
    assert "ARG BASE_IMAGE=192.168.145.90:5000/alpha-lakehouse/airflow:3.3.1-python3.11" in AF
    assert "v1.30.14" in AF and "sha256" in AF and "dl.k8s.io" in AF
    for d in ("pipelines", "packages", "configs", "contracts", "analytics", "apps/worker", "tests"):
        assert f"/workspace/{d}" in AF
    assert "/opt/airflow/dags" in AF and "/workspace/infra/airflow/dags" in AF
    assert "dbt deps" in AF
    assert AF.rstrip().splitlines()[-1].strip() == "USER airflow" or "\nUSER airflow" in AF

def test_airflow_bakes_dbt_profile_from_example():
    copy_analytics = "COPY analytics           /workspace/analytics"
    bake = "cp profiles.yml.example profiles.yml"
    assert bake in AF
    assert AF.index(copy_analytics) < AF.index(bake) < AF.index("chown -R airflow:root /workspace")

def test_airflow_does_not_set_pythonpath():
    assert "ENV PYTHONPATH" not in AF

def test_airflow_dags_dir_permissions_fixed():
    copy_dags = "COPY infra/airflow/dags  /opt/airflow/dags"
    assert copy_dags in AF
    copy_pos = AF.index(copy_dags)
    after_copy = AF[copy_pos + len(copy_dags):]
    assert any("chmod -R a+rX" in line and "/opt/airflow/dags" in line for line in after_copy.splitlines())
    assert any("chown -R airflow:root" in line and "/opt/airflow/dags" in line for line in after_copy.splitlines())

def test_airflow_installs_keycloak_provider():
    pin = "apache-airflow-providers-keycloak==0.11.0"
    assert pin in AF
    lines = AF.splitlines()
    idx = next(i for i, l in enumerate(lines) if pin in l)
    run_start = max(i for i in range(idx + 1) if lines[i].startswith("RUN "))
    assert "pip install" in lines[run_start] and "--no-cache-dir" in "\n".join(lines[run_start:idx + 1])
    last_user = [l for l in lines[:run_start] if l.startswith("USER ")][-1]
    assert last_user == "USER airflow"
    assert AF.index("dl.k8s.io") < AF.index(pin) < AF.index("COPY pipelines")


def test_worker_image_ships_pipelines_on_pythonpath():
    worker = Path("apps/worker/Dockerfile.k8s").read_text()
    assert "COPY pipelines/ /workspace/pipelines/" in worker
    assert "--from=builder /workspace/pipelines /workspace/pipelines" in worker
    assert "ENV PYTHONPATH=/app:/packages:/workspace" in worker


def test_superset_image():
    import re
    import subprocess
    df = Path("infra/superset/Dockerfile").read_text()
    lines = [l for l in df.splitlines() if l.strip()]
    assert "FROM apache/superset:6.1.0" in df
    assert re.search(r"trino(\[sqlalchemy\])?==\d+\.\d+", df)
    assert re.search(r"authlib==\d+\.\d+", df)
    assert "/app/.venv/bin/python" in df
    assert lines[-1].strip() == "USER superset"
    out = subprocess.run(["make", "-n", "-C", "k8s", "superset-image"],
                         capture_output=True, text=True, check=True).stdout
    assert "alpha-lakehouse/superset:6.1.0-1" in out
    assert "infra/superset/Dockerfile" in out or "../infra/superset" in out
    assert "REGISTRY_PUSH" in out or ":5001" in out
