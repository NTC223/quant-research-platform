import base64
import shutil
import subprocess
from pathlib import Path
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CHART_DIR = REPO_ROOT / "k8s/charts/airflow"
VALUES_OVERRIDE = CHART_DIR / "values-override.yaml"
INFRA_AIRFLOW_DIR = REPO_ROOT / "k8s/infra/airflow"

SERVICE_ALIASES_FILE = INFRA_AIRFLOW_DIR / "service-aliases.yaml"
RBAC_FILE = INFRA_AIRFLOW_DIR / "rbac-spark-exec.yaml"
PV_FILE = INFRA_AIRFLOW_DIR / "pv.yaml"
BOOTSTRAP_JOB_FILE = INFRA_AIRFLOW_DIR / "bootstrap-job.yaml"

EXPECTED_IMAGE = "192.168.145.90:5000/alpha-lakehouse/airflow-k8s:3.3.1-python3.11"


def _render_airflow_chart(extra_args=None):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    cmd = [
        "helm",
        "template",
        "alpha-airflow",
        str(CHART_DIR),
        "-n",
        "airflow",
        "-f",
        str(VALUES_OVERRIDE),
    ]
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


def _load_yaml_docs(file_path):
    assert file_path.is_file(), f"File {file_path} does not exist"
    with open(file_path, "r", encoding="utf-8") as f:
        return [d for d in yaml.safe_load_all(f) if d is not None]


def test_image_is_airflow_k8s():
    docs = _render_airflow_chart()
    workload_kinds = ("Deployment", "StatefulSet", "Job")
    workloads = [d for d in docs if d.get("kind") in workload_kinds]
    assert len(workloads) > 0, "No workloads found in rendered chart"

    for wl in workloads:
        pod_spec = wl["spec"]["template"]["spec"]
        containers = pod_spec.get("containers", [])
        init_containers = pod_spec.get("initContainers", [])
        all_containers = containers + init_containers
        assert len(all_containers) > 0, f"No containers in {wl['kind']}/{wl['metadata']['name']}"
        for c in all_containers:
            assert c.get("image") == EXPECTED_IMAGE, (
                f"Container {c.get('name')} in {wl['kind']}/{wl['metadata']['name']} "
                f"has image {c.get('image')}, expected {EXPECTED_IMAGE}"
            )


def test_no_dynamic_pvc():
    docs = _render_airflow_chart()
    pvcs = [d for d in docs if d.get("kind") == "PersistentVolumeClaim"]
    assert len(pvcs) == 0, f"Expected 0 PersistentVolumeClaims rendered from chart, got {len(pvcs)}: {[p['metadata']['name'] for p in pvcs]}"

    for d in docs:
        if d.get("kind") in ("StatefulSet", "Deployment"):
            name = d.get("metadata", {}).get("name", "")
            if "worker" in name or "triggerer" in name:
                vcts = d.get("spec", {}).get("volumeClaimTemplates")
                assert not vcts, f"Workload {name} has dynamic volumeClaimTemplates: {vcts}"

    found_logs_vol = False
    for d in docs:
        if d.get("kind") in ("StatefulSet", "Deployment", "Job"):
            pod_spec = d.get("spec", {}).get("template", {}).get("spec", {})
            for vol in pod_spec.get("volumes", []):
                if vol.get("name") == "logs":
                    pvc_source = vol.get("persistentVolumeClaim", {})
                    assert pvc_source.get("claimName") == "airflow-logs", (
                        f"Logs volume in {d['metadata']['name']} uses claimName {pvc_source.get('claimName')}, expected airflow-logs"
                    )
                    found_logs_vol = True
    assert found_logs_vol, "Did not find any volume named 'logs' with persistentVolumeClaim"


def test_disabled_components():
    docs = _render_airflow_chart()
    for d in docs:
        name = d.get("metadata", {}).get("name", "")
        kind = d.get("kind", "")
        assert name != "alpha-airflow-statsd", f"Found enabled component: {name}"
        assert name != "alpha-airflow-create-user-job", f"Found enabled component: {name}"
        assert not name.endswith("-statsd"), f"Found statsd component: {name}"
        assert kind != "NetworkPolicy", f"Found NetworkPolicy: {name}"
        assert "pgbouncer" not in name.lower(), f"Found pgbouncer object: {name}"


def test_metadata_and_broker():
    docs = _render_airflow_chart()
    secrets = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "Secret"}

    meta_sec = secrets.get("alpha-airflow-metadata")
    assert meta_sec is not None, "Secret alpha-airflow-metadata not found"
    meta_conn = base64.b64decode(meta_sec["data"]["connection"]).decode("utf-8")
    assert "postgres-service.platform.svc.cluster.local:5432/alpha_airflow" in meta_conn, (
        f"Metadata connection string does not contain expected host/db: {meta_conn}"
    )

    broker_sec = secrets.get("alpha-airflow-broker-url")
    assert broker_sec is not None, "Secret alpha-airflow-broker-url not found"
    broker_url = base64.b64decode(broker_sec["data"]["connection"]).decode("utf-8")
    assert broker_url == "redis://redis.platform.svc.cluster.local:6379/1", (
        f"Broker URL is {broker_url}, expected redis://redis.platform.svc.cluster.local:6379/1"
    )


def test_secret_names():
    docs = _render_airflow_chart()
    secrets = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "Secret"}

    for sname in ("alpha-airflow-fernet-key", "alpha-airflow-jwt-secret", "alpha-airflow-api-secret-key", "alpha-airflow-api-secret"):
        assert sname not in secrets, f"Chart unexpectedly rendered Secret: {sname}"

    found_fernet = False
    found_api = False
    found_jwt = False

    for d in docs:
        if d.get("kind") in ("Deployment", "StatefulSet", "Job"):
            pod_spec = d.get("spec", {}).get("template", {}).get("spec", {})
            for c in pod_spec.get("containers", []) + pod_spec.get("initContainers", []):
                for env in c.get("env", []):
                    sec_name = env.get("valueFrom", {}).get("secretKeyRef", {}).get("name")
                    if sec_name == "airflow-fernet-key":
                        found_fernet = True
                    elif sec_name == "airflow-api-secret":
                        found_api = True
                    elif sec_name == "airflow-jwt-secret":
                        found_jwt = True
            for vol in pod_spec.get("volumes", []):
                sec_name = vol.get("secret", {}).get("secretName")
                if sec_name == "airflow-fernet-key":
                    found_fernet = True
                elif sec_name == "airflow-api-secret":
                    found_api = True
                elif sec_name == "airflow-jwt-secret":
                    found_jwt = True

    assert found_fernet, "airflow-fernet-key not referenced in workload env/volumes"
    assert found_api, "airflow-api-secret not referenced in workload env/volumes"
    assert found_jwt, "airflow-jwt-secret not referenced in workload env/volumes"


def test_worker_env():
    docs = _render_airflow_chart()
    worker_wl = None
    for d in docs:
        if d.get("kind") in ("StatefulSet", "Deployment"):
            if d.get("metadata", {}).get("name") == "alpha-airflow-worker":
                worker_wl = d
                break
    assert worker_wl is not None, "alpha-airflow-worker workload not found"

    pod_spec = worker_wl["spec"]["template"]["spec"]
    assert pod_spec.get("serviceAccountName") == "alpha-airflow-worker", (
        f"Worker serviceAccountName is {pod_spec.get('serviceAccountName')}, expected alpha-airflow-worker"
    )

    worker_c = None
    for c in pod_spec.get("containers", []):
        if c.get("name") == "worker":
            worker_c = c
            break
    assert worker_c is not None, "worker container not found in alpha-airflow-worker pod"

    env_dict = {e["name"]: e.get("value") for e in worker_c.get("env", []) if "name" in e}
    assert env_dict.get("SPARK_EXEC_PREFIX") == "kubectl exec -n data spark-master-0 -c spark-master --"
    assert env_dict.get("TRINO_HOST") == "trino"
    assert env_dict.get("TRINO_CATALOG") == "lakehouse"
    assert env_dict.get("DBT_PROFILES_DIR") == "/workspace/analytics/dbt"
    assert env_dict.get("RUN_MANIFEST_ROOT") == "/workspace/artifacts/run-manifests"
    assert env_dict.get("PYICEBERG_CATALOG__DEFAULT__URI") == "thrift://hive-metastore:9083"
    assert env_dict.get("AWS_ENDPOINT_URL") == "http://minio:9000"
    assert "PYTHONPATH" not in env_dict, "PYTHONPATH must not be set in worker env"

    env_from = worker_c.get("envFrom", [])
    has_runtime_secret = any(
        ef.get("secretRef", {}).get("name") == "airflow-runtime-env" for ef in env_from
    )
    assert has_runtime_secret, "envFrom missing secretRef airflow-runtime-env"

    mounts = {m["name"]: m["mountPath"] for m in worker_c.get("volumeMounts", [])}
    volumes = {v["name"]: v for v in pod_spec.get("volumes", [])}

    manifest_mount = None
    for vol_name, mount_path in mounts.items():
        if mount_path == "/workspace/artifacts/run-manifests":
            manifest_mount = vol_name
            break
    assert manifest_mount is not None, "Volume mount at /workspace/artifacts/run-manifests not found in worker"

    vol_obj = volumes.get(manifest_mount, {})
    pvc_claim = vol_obj.get("persistentVolumeClaim", {}).get("claimName")
    assert pvc_claim == "airflow-run-manifests", (
        f"Volume {manifest_mount} claims PVC {pvc_claim}, expected airflow-run-manifests"
    )


def test_config_flags():
    docs = _render_airflow_chart()
    config_cm = None
    for d in docs:
        if d.get("kind") == "ConfigMap" and d.get("metadata", {}).get("name") == "alpha-airflow-config":
            config_cm = d
            break
    assert config_cm is not None, "ConfigMap alpha-airflow-config not found"

    cfg_text = config_cm.get("data", {}).get("airflow.cfg", "")
    assert "auth_manager = airflow.providers.keycloak.auth_manager.keycloak_auth_manager.KeycloakAuthManager" in cfg_text
    assert "dags_are_paused_at_creation = True" in cfg_text
    assert "load_examples = False" in cfg_text


def test_aliases():
    docs = _load_yaml_docs(SERVICE_ALIASES_FILE)
    expected_aliases = {
        "trino": "alpha-data-trino.data.svc.cluster.local",
        "spark-thriftserver": "spark-thriftserver.data.svc.cluster.local",
        "spark-master": "spark-master.data.svc.cluster.local",
        "minio": "alpha-data-minio.data.svc.cluster.local",
        "hive-metastore": "hive-metastore.data.svc.cluster.local",
        "postgres": "postgres-service.platform.svc.cluster.local",
        "redis": "redis.platform.svc.cluster.local",
        "airflow-apiserver": "alpha-airflow-api-server.airflow.svc.cluster.local",
    }
    services = [d for d in docs if d.get("kind") == "Service"]
    assert len(services) == 8, f"Expected 8 Services in service-aliases.yaml, got {len(services)}"

    actual_aliases = {}
    for svc in services:
        assert svc.get("metadata", {}).get("namespace") == "airflow", (
            f"Service {svc.get('metadata', {}).get('name')} namespace is not airflow"
        )
        assert svc.get("spec", {}).get("type") == "ExternalName", (
            f"Service {svc.get('metadata', {}).get('name')} type is not ExternalName"
        )
        name = svc.get("metadata", {}).get("name")
        ext = svc.get("spec", {}).get("externalName")
        actual_aliases[name] = ext

    assert actual_aliases == expected_aliases


def test_rbac_exec_scoped():
    docs = _load_yaml_docs(RBAC_FILE)
    roles = [d for d in docs if d.get("kind") == "Role"]
    role_bindings = [d for d in docs if d.get("kind") == "RoleBinding"]

    assert len(roles) == 1, f"Expected 1 Role, got {len(roles)}"
    assert len(role_bindings) == 1, f"Expected 1 RoleBinding, got {len(role_bindings)}"

    role = roles[0]
    assert role.get("metadata", {}).get("namespace") == "data"
    rules = role.get("rules", [])

    expected_rules = [
        {
            "apiGroups": [""],
            "resources": ["pods"],
            "verbs": ["get"],
            "resourceNames": ["spark-master-0"],
        },
        {
            "apiGroups": [""],
            "resources": ["pods/exec"],
            "verbs": ["create"],
            "resourceNames": ["spark-master-0"],
        },
    ]
    def _norm(r):
        return (
            tuple(sorted(r.get("apiGroups", []))),
            tuple(sorted(r.get("resources", []))),
            tuple(sorted(r.get("verbs", []))),
            tuple(sorted(r.get("resourceNames", []))),
        )
    assert sorted([_norm(r) for r in rules]) == sorted([_norm(r) for r in expected_rules]), (
        f"Role rules mismatch. Actual: {rules}"
    )

    rb = role_bindings[0]
    assert rb.get("metadata", {}).get("namespace") == "data"
    subjects = rb.get("subjects", [])
    assert len(subjects) == 1
    subj = subjects[0]
    assert subj.get("kind") == "ServiceAccount"
    assert subj.get("name") == "alpha-airflow-worker"
    assert subj.get("namespace") == "airflow"

    role_ref = rb.get("roleRef", {})
    assert role_ref.get("kind") == "Role"
    assert role_ref.get("name") == role.get("metadata", {}).get("name")


def test_static_pvs():
    docs = _load_yaml_docs(PV_FILE)
    pvs = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "PersistentVolume"}
    pvcs = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "PersistentVolumeClaim"}

    assert "alpha-airflow-run-manifests-pv" in pvs, "PV alpha-airflow-run-manifests-pv not found"
    assert "alpha-airflow-logs-pv" in pvs, "PV alpha-airflow-logs-pv not found"
    assert "airflow-run-manifests" in pvcs, "PVC airflow-run-manifests not found"
    assert "airflow-logs" in pvcs, "PVC airflow-logs not found"

    rm_pv = pvs["alpha-airflow-run-manifests-pv"]["spec"]
    assert rm_pv.get("nfs", {}).get("server") == "192.168.145.103"
    assert rm_pv.get("nfs", {}).get("path") == "/devops/run-manifests"
    assert "ReadWriteMany" in rm_pv.get("accessModes", [])
    assert rm_pv.get("capacity", {}).get("storage") == "2Gi"
    assert rm_pv.get("persistentVolumeReclaimPolicy") == "Retain"
    assert rm_pv.get("claimRef", {}).get("namespace") == "airflow"
    assert rm_pv.get("claimRef", {}).get("name") == "airflow-run-manifests"

    logs_pv = pvs["alpha-airflow-logs-pv"]["spec"]
    assert logs_pv.get("nfs", {}).get("server") == "192.168.145.103"
    assert logs_pv.get("nfs", {}).get("path") == "/devops/airflow-logs"
    assert "ReadWriteMany" in logs_pv.get("accessModes", [])
    assert logs_pv.get("capacity", {}).get("storage") == "5Gi"
    assert logs_pv.get("persistentVolumeReclaimPolicy") == "Retain"
    assert logs_pv.get("claimRef", {}).get("namespace") == "airflow"
    assert logs_pv.get("claimRef", {}).get("name") == "airflow-logs"

    for pvc_name in ("airflow-run-manifests", "airflow-logs"):
        pvc = pvcs[pvc_name]
        assert pvc.get("metadata", {}).get("namespace") == "airflow"
        assert pvc.get("spec", {}).get("storageClassName") == "nfs-storage"


def test_bootstrap_job():
    docs = _load_yaml_docs(BOOTSTRAP_JOB_FILE)
    jobs = [d for d in docs if d.get("kind") == "Job"]
    assert len(jobs) == 1, f"Expected 1 Job, got {len(jobs)}"

    job = jobs[0]
    assert job.get("metadata", {}).get("name") == "airflow-bootstrap"
    assert job.get("metadata", {}).get("namespace") == "airflow"

    spec = job.get("spec", {})
    assert spec.get("backoffLimit", 0) <= 2

    pod_spec = spec.get("template", {}).get("spec", {})
    assert pod_spec.get("restartPolicy") == "Never"

    containers = pod_spec.get("containers", [])
    assert len(containers) == 1
    c = containers[0]
    assert c.get("image") == EXPECTED_IMAGE

    env_from = c.get("envFrom", [])
    has_runtime_secret = any(
        ef.get("secretRef", {}).get("name") == "airflow-runtime-env" for ef in env_from
    )
    assert has_runtime_secret, "bootstrap container missing envFrom airflow-runtime-env"

    envs = {e["name"]: e for e in c.get("env", []) if "name" in e}
    assert "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN" in envs
    db_conn_src = envs["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"].get("valueFrom", {}).get("secretKeyRef", {})
    assert db_conn_src.get("name") == "alpha-airflow-metadata"
    assert db_conn_src.get("key") == "connection"
    assert envs.get("DBT_PROFILES_DIR", {}).get("value") == "/workspace/analytics/dbt"
    assert envs.get("DBT_TARGET_PATH", {}).get("value") == "/tmp/dbt-target"
    assert envs.get("DBT_LOG_PATH", {}).get("value") == "/tmp/dbt-logs"

    commands = c.get("command", []) + c.get("args", [])
    script = " ".join(commands)

    expected_order = [
        "airflow db check",
        "airflow users create",
        "connections delete spark_default",
        "connections add spark_default",
        "--conn-host spark://spark-master",
        "airflow pools set spark_raw 1",
        "dbt seed",
    ]

    last_idx = -1
    for token in expected_order:
        idx = script.find(token)
        assert idx != -1, f"Script missing expected token: '{token}'"
        assert idx > last_idx, f"Token '{token}' found at {idx} but expected after position {last_idx}"
        last_idx = idx


def test_migrate_job_not_a_hook():
    docs = _render_airflow_chart()
    migrate_jobs = [
        d
        for d in docs
        if d.get("kind") == "Job"
        and d.get("metadata", {}).get("name") == "alpha-airflow-run-airflow-migrations"
    ]
    assert len(migrate_jobs) == 1, (
        f"Expected 1 Job named alpha-airflow-run-airflow-migrations, found {len(migrate_jobs)}"
    )
    job = migrate_jobs[0]
    annotations = job.get("metadata", {}).get("annotations") or {}
    assert "helm.sh/hook" not in annotations, (
        f"Job alpha-airflow-run-airflow-migrations must not have helm.sh/hook annotation, found: {annotations}"
    )


def test_airflow_image_pull_always():
    docs = _render_airflow_chart()
    workload_kinds = ("Deployment", "StatefulSet", "Job")
    workloads = [d for d in docs if d.get("kind") in workload_kinds]
    assert len(workloads) > 0, "No workloads found in rendered chart"

    found_chart_containers = 0
    for wl in workloads:
        pod_spec = wl["spec"]["template"]["spec"]
        containers = pod_spec.get("containers", [])
        init_containers = pod_spec.get("initContainers", [])
        all_containers = containers + init_containers
        for c in all_containers:
            image = c.get("image", "")
            if "airflow-k8s" in image:
                found_chart_containers += 1
                assert c.get("imagePullPolicy") == "Always", (
                    f"Container {c.get('name')} in {wl['kind']}/{wl['metadata']['name']} "
                    f"has imagePullPolicy {c.get('imagePullPolicy')}, expected 'Always'"
                )

    assert found_chart_containers > 0, "No airflow-k8s containers found in rendered chart workloads"

    bootstrap_docs = _load_yaml_docs(BOOTSTRAP_JOB_FILE)
    bootstrap_jobs = [d for d in bootstrap_docs if d.get("kind") == "Job"]
    assert len(bootstrap_jobs) == 1, f"Expected 1 bootstrap Job, got {len(bootstrap_jobs)}"
    bj = bootstrap_jobs[0]
    b_spec = bj.get("spec", {}).get("template", {}).get("spec", {})
    b_containers = b_spec.get("containers", []) + b_spec.get("initContainers", [])
    assert len(b_containers) > 0, "No containers found in bootstrap-job"
    found_bootstrap_containers = 0
    for c in b_containers:
        image = c.get("image", "")
        if "airflow-k8s" in image:
            found_bootstrap_containers += 1
            assert c.get("imagePullPolicy") == "Always", (
                f"Container {c.get('name')} in bootstrap-job has imagePullPolicy "
                f"{c.get('imagePullPolicy')}, expected 'Always'"
            )
    assert found_bootstrap_containers > 0, "No airflow-k8s containers found in bootstrap-job"


def test_bootstrap_uses_fab_and_verifies_admin():
    docs = _load_yaml_docs(BOOTSTRAP_JOB_FILE)
    jobs = [d for d in docs if d.get("kind") == "Job"]
    assert len(jobs) == 1, f"Expected 1 Job in bootstrap-job.yaml, got {len(jobs)}"
    job = jobs[0]
    c = job["spec"]["template"]["spec"]["containers"][0]

    envs = {e["name"]: e.get("value") for e in c.get("env", []) if "name" in e}
    expected_auth_mgr = "airflow.providers.fab.auth_manager.fab_auth_manager.FabAuthManager"
    assert envs.get("AIRFLOW__CORE__AUTH_MANAGER") == expected_auth_mgr, (
        f"Expected AIRFLOW__CORE__AUTH_MANAGER={expected_auth_mgr}, got {envs.get('AIRFLOW__CORE__AUTH_MANAGER')}"
    )

    commands = c.get("command", []) + c.get("args", [])
    script = " ".join(commands)

    idx_create = script.find("users create")
    idx_list = script.find("users list")
    idx_grep = script.find("grep -qw admin")
    idx_exit = script.find("exit 1")
    idx_delete = script.find("connections delete")

    assert idx_create != -1, "Script missing 'users create'"
    assert idx_list != -1, "Script missing 'users list'"
    assert idx_grep != -1, "Script missing 'grep -qw admin'"
    assert idx_exit != -1, "Script missing 'exit 1'"
    assert idx_delete != -1, "Script missing 'connections delete'"

    assert idx_create < idx_list < idx_delete, (
        f"'users list' ({idx_list}) must be after 'users create' ({idx_create}) and before 'connections delete' ({idx_delete})"
    )
    assert idx_create < idx_grep < idx_delete, (
        f"'grep -qw admin' ({idx_grep}) must be after 'users create' ({idx_create}) and before 'connections delete' ({idx_delete})"
    )
    assert idx_create < idx_exit < idx_delete, (
        f"'exit 1' ({idx_exit}) must be after 'users create' ({idx_create}) and before 'connections delete' ({idx_delete})"
    )


def test_flower_enabled_with_limits():
    docs = _render_airflow_chart()
    flower = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-airflow-flower"]
    assert len(flower) == 1
    c = flower[0]["spec"]["template"]["spec"]["containers"][0]
    assert c["resources"]["requests"] == {"cpu": "50m", "memory": "224Mi"}
    assert c["resources"]["limits"] == {"cpu": "200m", "memory": "448Mi"}


