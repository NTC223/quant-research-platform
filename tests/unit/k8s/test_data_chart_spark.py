import shutil
import subprocess
from pathlib import Path
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
VALUES_FILE = REPO_ROOT / "k8s/charts/data/values.yaml"
COMPOSE_DEFAULTS = REPO_ROOT / "infra/spark/conf/spark-defaults.conf"


def _render_chart(extra_args=None):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    cmd = ["helm", "template", "alpha-data", "k8s/charts/data", "-n", "data"]
    if extra_args:
        cmd.extend(extra_args)
    res = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _find_workload(docs, kind, name):
    for d in docs:
        if d.get("kind") == kind and d.get("metadata", {}).get("name") == name:
            return d
    return None


def test_renders_three_spark_workloads():
    docs = _render_chart()
    master = _find_workload(docs, "StatefulSet", "spark-master")
    assert master is not None, "StatefulSet spark-master not found"
    assert master.get("spec", {}).get("replicas") == 0
    assert master.get("spec", {}).get("serviceName") == "spark-master-headless"

    worker = _find_workload(docs, "StatefulSet", "spark-worker")
    assert worker is not None, "StatefulSet spark-worker not found"
    assert worker.get("spec", {}).get("replicas") == 0

    thrift = _find_workload(docs, "Deployment", "spark-thriftserver")
    assert thrift is not None, "Deployment spark-thriftserver not found"
    assert thrift.get("spec", {}).get("replicas") == 0


def test_every_spark_container_advertises_pod_ip():
    docs = _render_chart()
    workloads = [
        _find_workload(docs, "StatefulSet", "spark-master"),
        _find_workload(docs, "StatefulSet", "spark-worker"),
        _find_workload(docs, "Deployment", "spark-thriftserver"),
    ]
    for wl in workloads:
        assert wl is not None
        containers = wl["spec"]["template"]["spec"]["containers"]
        for c in containers:
            envs = c.get("env", [])
            env_names = [e["name"] for e in envs]
            assert "POD_IP" in env_names
            assert "SPARK_LOCAL_IP" in env_names
            assert "SPARK_LOCAL_HOSTNAME" in env_names
            assert "SPARK_NO_DAEMONIZE" in env_names

            idx_pod_ip = env_names.index("POD_IP")
            idx_local_ip = env_names.index("SPARK_LOCAL_IP")
            idx_local_host = env_names.index("SPARK_LOCAL_HOSTNAME")
            assert idx_pod_ip < idx_local_ip
            assert idx_pod_ip < idx_local_host

            env_map = {e["name"]: e for e in envs}
            pod_ip_val = env_map["POD_IP"].get("valueFrom", {}).get("fieldRef", {}).get("fieldPath")
            assert pod_ip_val == "status.podIP"
            assert env_map["SPARK_LOCAL_IP"].get("value") == "$(POD_IP)"
            assert env_map["SPARK_LOCAL_HOSTNAME"].get("value") == "$(POD_IP)"
            assert env_map["SPARK_NO_DAEMONIZE"].get("value") == "true"


def test_resources_match_spec():
    docs = _render_chart()
    master = _find_workload(docs, "StatefulSet", "spark-master")
    worker = _find_workload(docs, "StatefulSet", "spark-worker")
    thrift = _find_workload(docs, "Deployment", "spark-thriftserver")

    assert master is not None and worker is not None and thrift is not None

    master_res = master["spec"]["template"]["spec"]["containers"][0]["resources"]
    assert master_res["requests"]["cpu"] == "250m"
    assert master_res["requests"]["memory"] == "768Mi"
    assert str(master_res["limits"]["cpu"]) == "2"
    assert master_res["limits"]["memory"] == "2Gi"

    worker_c = worker["spec"]["template"]["spec"]["containers"][0]
    worker_res = worker_c["resources"]
    assert str(worker_res["requests"]["cpu"]) == "1"
    assert worker_res["requests"]["memory"] == "8Gi"
    assert str(worker_res["limits"]["cpu"]) == "4"
    assert worker_res["limits"]["memory"] == "10Gi"

    worker_envs = {e["name"]: str(e.get("value")) for e in worker_c.get("env", [])}
    assert worker_envs.get("SPARK_WORKER_CORES") == "4"
    assert worker_envs.get("SPARK_WORKER_MEMORY") == "8g"

    thrift_res = thrift["spec"]["template"]["spec"]["containers"][0]["resources"]
    assert thrift_res["requests"]["cpu"] == "250m"
    assert thrift_res["requests"]["memory"] == "5632Mi"
    assert str(thrift_res["limits"]["cpu"]) == "2"
    assert thrift_res["limits"]["memory"] == "7Gi"


def test_thrift_command_flags():
    docs = _render_chart()
    thrift = _find_workload(docs, "Deployment", "spark-thriftserver")
    assert thrift is not None
    container = thrift["spec"]["template"]["spec"]["containers"][0]

    cmd_parts = container.get("command", []) + container.get("args", [])
    cmd_str = " ".join(cmd_parts)

    assert "start-thriftserver.sh" in cmd_str
    assert "--master spark://spark-master:7077" in cmd_str
    assert "spark.sql.codegen.wholeStage=false" in cmd_str
    assert "spark.cores.max=8" in cmd_str
    assert "spark.executor.cores=4" in cmd_str
    assert "spark.executor.memory=5g" in cmd_str
    assert "spark.driver.memory=5g" in cmd_str
    assert "spark.sql.shuffle.partitions=48" in cmd_str

    readiness = container.get("readinessProbe", {})
    assert readiness.get("tcpSocket", {}).get("port") == 10000


def test_worker_points_at_master_service():
    docs = _render_chart()
    worker = _find_workload(docs, "StatefulSet", "spark-worker")
    assert worker is not None
    container = worker["spec"]["template"]["spec"]["containers"][0]
    args = container.get("args", [])
    cmd_parts = container.get("command", []) + args
    assert any("spark://spark-master:7077" in a for a in args) or "spark://spark-master:7077" in " ".join(cmd_parts)


def test_spark_defaults_configmap_keys_match_compose():
    docs = _render_chart()
    cm = None
    for d in docs:
        if d.get("kind") == "ConfigMap" and d.get("metadata", {}).get("name") == "spark-defaults-k8s":
            cm = d
            break
    assert cm is not None, "ConfigMap spark-defaults-k8s not found"

    conf_text = cm.get("data", {}).get("spark-defaults.conf", "")
    k8s_conf = {}
    for line in conf_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 1:
            k8s_conf[parts[0]] = ""
        elif len(parts) == 2:
            k8s_conf[parts[0]] = parts[1]

    compose_text = COMPOSE_DEFAULTS.read_text()
    compose_conf = {}
    for line in compose_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            compose_conf[parts[0]] = parts[1]

    assert set(k8s_conf.keys()) == set(compose_conf.keys())
    assert k8s_conf["spark.sql.catalog.lakehouse.uri"] == "thrift://hive-metastore.data.svc.cluster.local:9083"
    assert k8s_conf["spark.hadoop.fs.s3a.endpoint"] == "http://alpha-data-minio.data.svc.cluster.local:9000"

    values = yaml.safe_load(VALUES_FILE.read_text())
    hive_s3 = values["hive-metastore"]["s3"]
    assert k8s_conf["spark.hadoop.fs.s3a.access.key"] == hive_s3["accessKey"]
    assert k8s_conf["spark.hadoop.fs.s3a.secret.key"] == hive_s3["secretKey"]

    for k, v in compose_conf.items():
        if k not in (
            "spark.sql.catalog.lakehouse.uri",
            "spark.hadoop.fs.s3a.endpoint",
            "spark.hadoop.fs.s3a.access.key",
            "spark.hadoop.fs.s3a.secret.key",
        ):
            assert k8s_conf[k] == v, f"Key {k} mismatch: {k8s_conf[k]} != {v}"

    assert not any("codegen" in k for k in k8s_conf.keys())


def test_spark_defaults_mounted_with_subpath():
    docs = _render_chart()
    workloads = [
        _find_workload(docs, "StatefulSet", "spark-master"),
        _find_workload(docs, "StatefulSet", "spark-worker"),
        _find_workload(docs, "Deployment", "spark-thriftserver"),
    ]
    for wl in workloads:
        assert wl is not None
        pod_spec = wl["spec"]["template"]["spec"]
        vm = pod_spec["containers"][0].get("volumeMounts", [])
        mount = next((m for m in vm if m.get("mountPath") == "/opt/spark/conf/spark-defaults.conf"), None)
        assert mount is not None, f"mount /opt/spark/conf/spark-defaults.conf missing in {wl['metadata']['name']}"
        assert mount.get("subPath") == "spark-defaults.conf"

        vol_name = mount["name"]
        volumes = pod_spec.get("volumes", [])
        vol = next((v for v in volumes if v.get("name") == vol_name), None)
        assert vol is not None
        assert vol.get("configMap", {}).get("name") == "spark-defaults-k8s"


def test_master_env_and_manifest_volume():
    docs = _render_chart()
    master = _find_workload(docs, "StatefulSet", "spark-master")
    assert master is not None

    container = master["spec"]["template"]["spec"]["containers"][0]
    envs = {e["name"]: e.get("value") for e in container.get("env", [])}
    assert envs.get("PYTHONPATH") == "/workspace"
    assert envs.get("RUN_MANIFEST_ROOT") == "/workspace/artifacts/run-manifests"

    vms = container.get("volumeMounts", [])
    manifest_mount = next((m for m in vms if m.get("mountPath") == "/workspace/artifacts/run-manifests"), None)
    assert manifest_mount is not None

    vols = master["spec"]["template"]["spec"].get("volumes", [])
    manifest_vol = next((v for v in vols if v.get("name") == manifest_mount["name"]), None)
    assert manifest_vol is not None
    assert manifest_vol.get("persistentVolumeClaim", {}).get("claimName") == "spark-run-manifests"

    pv = None
    for d in docs:
        if d.get("kind") == "PersistentVolume" and d.get("metadata", {}).get("name") == "alpha-data-run-manifests-pv":
            pv = d
            break
    assert pv is not None, "PV alpha-data-run-manifests-pv not found"
    assert pv["spec"]["nfs"]["server"] == "192.168.145.103"
    assert pv["spec"]["nfs"]["path"] == "/devops/run-manifests"
    assert pv["spec"]["accessModes"] == ["ReadWriteMany"]
    assert pv["spec"]["persistentVolumeReclaimPolicy"] == "Retain"
    claim_ref = pv["spec"]["claimRef"]
    assert f"{claim_ref['namespace']}/{claim_ref['name']}" == "data/spark-run-manifests"


def test_services():
    docs = _render_chart()
    master_svc = next(
        (d for d in docs if d.get("kind") == "Service" and d.get("metadata", {}).get("name") == "spark-master"),
        None,
    )
    assert master_svc is not None
    master_ports = {p["port"] for p in master_svc["spec"]["ports"]}
    assert master_ports == {7077, 8080}

    headless_svc = next(
        (d for d in docs if d.get("kind") == "Service" and d.get("metadata", {}).get("name") == "spark-master-headless"),
        None,
    )
    assert headless_svc is not None
    assert headless_svc["spec"].get("clusterIP") == "None"

    worker_headless_svc = next(
        (d for d in docs if d.get("kind") == "Service" and d.get("metadata", {}).get("name") == "spark-worker-headless"),
        None,
    )
    assert worker_headless_svc is not None
    assert worker_headless_svc["spec"].get("clusterIP") == "None"

    thrift_svc = next(
        (d for d in docs if d.get("kind") == "Service" and d.get("metadata", {}).get("name") == "spark-thriftserver"),
        None,
    )
    assert thrift_svc is not None
    thrift_ports = {p["port"] for p in thrift_svc["spec"]["ports"]}
    assert thrift_ports == {10000, 4040}


def test_disabled_renders_nothing():
    docs = _render_chart(extra_args=["--set", "sparkStandalone.enabled=false"])
    spark_objs = [
        d for d in docs
        if d.get("metadata", {}).get("name", "").startswith("spark-")
        or d.get("metadata", {}).get("name", "") == "alpha-data-run-manifests-pv"
    ]
    assert len(spark_objs) == 0


def test_lakehouse_bucket_and_trino_catalog():
    values = yaml.safe_load(VALUES_FILE.read_text())
    minio_buckets = values.get("minio", {}).get("buckets", [])
    lakehouse_bucket = next((b for b in minio_buckets if b.get("name") == "lakehouse"), None)
    assert lakehouse_bucket is not None, "minio.buckets missing lakehouse"
    assert lakehouse_bucket.get("policy") == "none"
    assert lakehouse_bucket.get("purge") is False

    trino_catalogs = values.get("trino", {}).get("catalogs", {})
    assert "hive" in trino_catalogs, "trino.catalogs.hive was removed"
    assert "lakehouse" in trino_catalogs, "trino.catalogs.lakehouse missing"

    lakehouse_cat = trino_catalogs["lakehouse"]
    assert "connector.name=iceberg" in lakehouse_cat
    assert "iceberg.catalog.type=hive_metastore" in lakehouse_cat
    assert "thrift://hive-metastore.data.svc.cluster.local:9083" in lakehouse_cat
    assert "http://alpha-data-minio.data.svc.cluster.local:9000" in lakehouse_cat
    assert "s3.aws-access-key" not in lakehouse_cat


def test_service_links_disabled():
    docs = _render_chart()
    workloads = [
        _find_workload(docs, "StatefulSet", "spark-master"),
        _find_workload(docs, "StatefulSet", "spark-worker"),
        _find_workload(docs, "Deployment", "spark-thriftserver"),
    ]
    for wl in workloads:
        assert wl is not None
        pod_spec = wl["spec"]["template"]["spec"]
        assert pod_spec.get("enableServiceLinks") is False


def test_worker_anti_affinity_by_hostname():
    w = _find_workload(_render_chart(), "StatefulSet", "spark-worker")
    term = w["spec"]["template"]["spec"]["affinity"]["podAntiAffinity"][
        "preferredDuringSchedulingIgnoredDuringExecution"][0]
    assert term["weight"] == 100
    assert term["podAffinityTerm"]["topologyKey"] == "kubernetes.io/hostname"
    assert term["podAffinityTerm"]["labelSelector"]["matchLabels"]["app.kubernetes.io/name"] == "spark-worker"


def test_master_recovery_env_and_mount():
    m = _find_workload(_render_chart(), "StatefulSet", "spark-master")
    pod = m["spec"]["template"]["spec"]
    c = pod["containers"][0]
    env = {e["name"]: e.get("value") for e in c["env"]}
    assert env["SPARK_MASTER_OPTS"] == (
        "-Dspark.deploy.recoveryMode=FILESYSTEM -Dspark.deploy.recoveryDirectory=/recovery")
    mount = next(v for v in c["volumeMounts"] if v["mountPath"] == "/recovery")
    vol = next(v for v in pod["volumes"] if v["name"] == mount["name"])
    assert vol["persistentVolumeClaim"]["claimName"] == "spark-recovery"


def test_recovery_pv_pvc():
    docs = _render_chart()
    pv = _find_workload(docs, "PersistentVolume", "alpha-data-spark-recovery-pv")
    assert pv["spec"]["nfs"] == {"server": "192.168.145.103", "path": "/devops/spark-recovery"}
    assert pv["spec"]["persistentVolumeReclaimPolicy"] == "Retain"
    assert pv["spec"]["accessModes"] == ["ReadWriteOnce"]
    assert pv["spec"]["capacity"]["storage"] == "1Gi"
    assert pv["spec"]["claimRef"] == {"namespace": "data", "name": "spark-recovery"}
    pvc = _find_workload(docs, "PersistentVolumeClaim", "spark-recovery")
    assert pvc["spec"]["storageClassName"] == "nfs-storage"


def test_recovery_only_on_master():
    docs = _render_chart()
    for kind, name in (("StatefulSet", "spark-worker"), ("Deployment", "spark-thriftserver")):
        c = _find_workload(docs, kind, name)["spec"]["template"]["spec"]["containers"][0]
        assert "SPARK_MASTER_OPTS" not in [e["name"] for e in c.get("env", [])]
    cm = _find_workload(docs, "ConfigMap", "spark-defaults-k8s")
    assert "recoveryMode" not in cm["data"]["spark-defaults.conf"]
