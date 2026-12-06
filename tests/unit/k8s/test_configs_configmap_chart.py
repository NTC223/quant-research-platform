from pathlib import Path
import re
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CHART = REPO_ROOT / "k8s/charts/platform"
CONFIGS = REPO_ROOT / "configs"
SUBDIRS = ("fields", "universes", "challenge")
CONSUMERS = {"api-deployment", "api-internal-deployment", "alpha-worker"}

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed")


def _expected_files() -> dict[str, str]:
    return {
        path.relative_to(CONFIGS).as_posix(): path.read_text()
        for sub in SUBDIRS
        for path in (CONFIGS / sub).rglob("*")
        if path.suffix in {".yaml", ".yml"}
    }


@pytest.fixture(scope="module")
def docs() -> list[dict]:
    out = subprocess.run(
        ["helm", "template", "alpha-platform", str(CHART), "-n", "platform",
         "--set", "api.enabled=true,apiInternal.enabled=true,worker.enabled=true"],
        check=True, capture_output=True, text=True,
    ).stdout
    return [d for d in yaml.safe_load_all(out) if d]


def _configmap(docs: list[dict]) -> dict:
    return next(d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "alpha-configs")


def _consumers(docs: list[dict]) -> dict[str, dict]:
    return {
        d["metadata"]["name"]: d
        for d in docs
        if d["kind"] == "Deployment" and d["metadata"]["name"] in CONSUMERS
    }


def test_configmap_chua_dung_noi_dung_file_cua_repo(docs):
    data = _configmap(docs).get("data") or {}
    assert sorted(data.values()) == sorted(_expected_files().values())


def test_configmap_key_hop_le(docs):
    for key in _configmap(docs).get("data") or {}:
        assert re.fullmatch(r"[-._a-zA-Z0-9]+", key), key


def test_configmap_duoi_gioi_han_1mib(docs):
    assert sum(len(v.encode()) for v in (_configmap(docs).get("data") or {}).values()) < 1024 * 1024


def test_moi_deployment_mount_dung_duong_dan_code_doc(docs):
    consumers = _consumers(docs)
    assert set(consumers) == CONSUMERS
    data = _configmap(docs)["data"]
    expected = _expected_files()
    for name, deploy in consumers.items():
        volume = next(v for v in deploy["spec"]["template"]["spec"]["volumes"] if v["name"] == "alpha-configs")
        items = {i["path"]: i["key"] for i in volume["configMap"]["items"]}
        assert set(items) == set(expected), name
        for path, key in items.items():
            assert data[key] == expected[path], (name, path)


def test_doi_config_thi_pod_duoc_cuon_lai(docs):
    for name, deploy in _consumers(docs).items():
        annotations = deploy["spec"]["template"]["metadata"].get("annotations") or {}
        assert re.fullmatch(r"[0-9a-f]{64}", annotations.get("checksum/configs", "")), name


def test_worker_can_find_iceberg_catalog(docs):
    (cm,) = [d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "worker-configmap"]
    data = cm["data"]
    assert data["PYICEBERG_CATALOG__DEFAULT__TYPE"] == "hive"
    assert data["PYICEBERG_CATALOG__DEFAULT__URI"] == "thrift://hive-metastore.data.svc.cluster.local:9083"
    assert data["PYICEBERG_CATALOG__DEFAULT__S3__ENDPOINT"] == data["AWS_ENDPOINT_URL"]


def test_worker_memory_fits_a_measured_simulation(docs):
    (worker,) = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-worker"]
    res = worker["spec"]["template"]["spec"]["containers"][0]["resources"]
    assert res["limits"]["memory"] == "16384Mi" and res["requests"]["memory"] == "4096Mi"
    assert str(res["limits"]["cpu"]) == "8"


def test_worker_redis_connection_survives_idle(docs):
    (cm,) = [d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "worker-configmap"]
    url = cm["data"]["REDIS_URL"]
    assert "health_check_interval=" in url and "socket_keepalive=true" in url


def test_worker_does_not_ask_aws_for_bucket_region(docs):
    (cm,) = [d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "worker-configmap"]
    assert cm["data"]["PYICEBERG_CATALOG__DEFAULT__S3__REGION"] == cm["data"]["AWS_REGION"]
