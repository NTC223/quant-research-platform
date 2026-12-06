import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
VIP = "192.168.145.103"
STATIC_PV_FILES = [
    "k8s/infra/data-pvs.yaml",
    "k8s/infra/airflow/pv.yaml",
    "k8s/infra/monitoring/pv.yaml",
    "k8s/infra/monitoring/loki-pv.yaml",
    "k8s/infra/vault/pv.yaml",
]
CHARTS = [("alpha-data", "k8s/charts/data", "data"), ("alpha-platform", "k8s/charts/platform", "platform")]


def _pvs(docs):
    return [d for d in docs if d and d.get("kind") == "PersistentVolume" and "nfs" in d.get("spec", {})]


def _static_pvs():
    out = []
    for f in STATIC_PV_FILES:
        out += _pvs(yaml.safe_load_all((REPO_ROOT / f).read_text()))
    return out


def _chart_pvs():
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    out = []
    for release, chart, ns in CHARTS:
        res = subprocess.run(["helm", "template", release, chart, "-n", ns],
                             cwd=REPO_ROOT, capture_output=True, text=True, check=True)
        out += _pvs(yaml.safe_load_all(res.stdout))
    return out


def test_every_nfs_pv_is_on_vip():
    pvs = _static_pvs() + _chart_pvs()
    assert len(pvs) == 12, sorted(p["metadata"]["name"] for p in pvs)
    assert {p["spec"]["nfs"]["server"] for p in pvs} == {VIP}
    assert all(p["spec"]["nfs"]["path"].startswith("/devops/") for p in pvs)


def test_every_vip_pv_mounts_nfs_4_1():
    for pv in _static_pvs() + _chart_pvs():
        assert "nfsvers=4.1" in pv["spec"].get("mountOptions", []), pv["metadata"]["name"]


EXPECTED_SIZES = {"/devops/minio": "61Gi", "/devops/postgres": "5Gi", "/devops/kafka": "6Gi", "/devops/airflow-logs": "5Gi", "/devops/loki": "5Gi"}


def _render(release, chart, ns):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    res = subprocess.run(["helm", "template", release, chart, "-n", ns],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def test_pv_capacity_as_agreed():
    caps = {pv["spec"]["nfs"]["path"]: pv["spec"]["capacity"]["storage"] for pv in _static_pvs() + _chart_pvs()}
    for path, size in EXPECTED_SIZES.items():
        assert caps[path] == size, path


def test_claims_request_what_their_pv_offers():
    data = _render("alpha-data", "k8s/charts/data", "data")
    platform = _render("alpha-platform", "k8s/charts/platform", "platform")
    (minio_pvc,) = [d for d in data if d["kind"] == "PersistentVolumeClaim" and d["metadata"]["name"] == "alpha-data-minio"]
    assert minio_pvc["spec"]["resources"]["requests"]["storage"] == "15Gi"
    (pool,) = [d for d in data if d["kind"] == "KafkaNodePool"]
    assert pool["spec"]["storage"]["size"] == "6Gi"
    (pg_pvc,) = [d for d in platform if d["kind"] == "PersistentVolumeClaim" and d["metadata"]["name"] == "postgres-pvc"]
    assert pg_pvc["spec"]["resources"]["requests"]["storage"] == "5Gi"


def test_minio_tolerates_one_nfs_failover():
    data = _render("alpha-data", "k8s/charts/data", "data")
    (dep,) = [d for d in data if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-data-minio"]
    env = {e["name"]: e.get("value") for e in dep["spec"]["template"]["spec"]["containers"][0].get("env", [])}
    assert env.get("MINIO_DRIVE_MAX_TIMEOUT") == "90s"


def test_ganesha_ha_recovery_config():
    d = REPO_ROOT / "k8s/infra/storage-ha"
    conf = (d / "ganesha.conf").read_text()
    assert "Clustered = false;" in conf and "RecoveryBackend = fs;" in conf and "Grace_Period = 30;" in conf
    assert 'notify "/etc/keepalived/ganesha-vip-notify.sh"' in (d / "keepalived.conf.tmpl").read_text()
    assert "hostname nfs-devops" in (d / "30-shared-identity.conf").read_text()
    notify = (d / "ganesha-vip-notify.sh").read_text()
    assert "org.ganesha.nfsd.admin.grace" in notify and '"5:$p"' in notify


def test_ganesha_waits_for_shared_storage_instead_of_failing():
    dropin = (REPO_ROOT / "k8s/infra/storage-ha/30-shared-identity.conf").read_text()
    assert "Requires=run-gluster-shared_storage.mount" not in dropin
    assert "ExecStartPre=/usr/local/sbin/wait-shared-storage.sh" in dropin
    wait = (REPO_ROOT / "k8s/infra/storage-ha/wait-shared-storage.sh").read_text()
    assert "mount /run/gluster/shared_storage" in wait and "mountpoint -q /run/gluster/shared_storage" in wait


import re

VOLUMES_FILE = REPO_ROOT / "k8s/infra/storage-ha/volumes.conf"


def _volumes():
    out = {}
    for line in VOLUMES_FILE.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            vol, size, *dirs = line.split()
            out[vol] = (int(size.rstrip("G")), dirs)
    return out


def _exports():
    text = (REPO_ROOT / "k8s/infra/storage-ha/ganesha.conf").read_text()
    out = {}
    for blk in re.findall(r"EXPORT \{(.*?)\n\}", text, re.S):
        pseudo = re.search(r'Pseudo = "([^"]+)"', blk).group(1)
        out[pseudo] = (re.search(r'Volume = "([^"]+)"', blk).group(1), re.search(r'Volpath = "([^"]+)"', blk).group(1))
    return out


def test_every_pv_path_has_its_own_export_on_the_right_volume():
    vols, exps = _volumes(), _exports()
    owner = {d: v for v, (_, dirs) in vols.items() for d in dirs}
    assert len(owner) == sum(len(d) for _, d in vols.values()), "một thư mục nằm ở hai volume"
    for pv in _static_pvs() + _chart_pvs():
        path = pv["spec"]["nfs"]["path"]
        d = path.removeprefix("/devops/")
        vol, volpath = exps[path]
        assert vol == owner[d], (path, vol)
        assert volpath == ("/" if len(vols[vol][1]) == 1 else f"/{d}"), (path, volpath)
    assert set(exps) == {f"/devops/{d}" for d in owner}, "export thừa / thiếu"


def test_lv_size_is_sum_of_pv_capacities():
    caps = {pv["spec"]["nfs"]["path"].removeprefix("/devops/"): int(pv["spec"]["capacity"]["storage"].rstrip("Gi"))
            for pv in _static_pvs() + _chart_pvs()}
    for vol, (size, dirs) in _volumes().items():
        assert size == sum(caps[d] for d in dirs), (vol, size, {d: caps[d] for d in dirs})


KAFKA_BYTES = 32 * 1024 * 1024


def test_kafka_bounded_by_bytes_within_its_volume():
    data = _render("alpha-data", "k8s/charts/data", "data")
    (kafka,) = [d for d in data if d["kind"] == "Kafka"]
    cfg = kafka["spec"]["kafka"]["config"]
    assert int(cfg["log.retention.bytes"]) == KAFKA_BYTES and int(cfg["log.segment.bytes"]) == KAFKA_BYTES
    parts = sum(d["spec"]["partitions"] for d in data if d["kind"] == "KafkaTopic")
    lv_gib = _volumes()["vol_kafka"][0]
    assert parts * 2 * KAFKA_BYTES + 256 * 1024**2 <= 0.8 * lv_gib * 1024**3, (parts, lv_gib)


def test_kafka_byte_limits_render_as_integers():
    data = _render("alpha-data", "k8s/charts/data", "data")
    (kafka,) = [d for d in data if d["kind"] == "Kafka"]
    cfg = kafka["spec"]["kafka"]["config"]
    assert type(cfg["log.retention.bytes"]) is int and type(cfg["log.segment.bytes"]) is int


def test_kafka_broker_does_not_recompress_messages():
    data = _render("alpha-data", "k8s/charts/data", "data")
    (kafka,) = [d for d in data if d["kind"] == "Kafka"]
    assert kafka["spec"]["kafka"]["config"]["compression.type"] == "producer"


def test_kafka_pod_backed_up_without_losing_labels():
    data = _render("alpha-data", "k8s/charts/data", "data")
    (pool,) = [d for d in data if d["kind"] == "KafkaNodePool"]
    meta = pool["spec"]["template"]["pod"]["metadata"]
    assert meta["annotations"]["backup.velero.io/backup-volumes"] == "data"
    assert meta["labels"]["app.kubernetes.io/name"] == "kafka"


K8S_NFS_CLIENTS = {"192.168.145.95", "192.168.145.96", "192.168.145.97", "192.168.145.99"}


def test_exports_only_allow_k8s_nodes():
    text = (REPO_ROOT / "k8s/infra/storage-ha/ganesha.conf").read_text()
    blocks = re.findall(r"EXPORT \{(.*?)\n\}", text, re.S)
    assert len(blocks) == 11
    for blk in blocks:
        head = blk.split("CLIENT")[0]
        assert re.search(r"^\s*Access_Type = None;", head, re.M), "mặc định phải chặn"
        (client,) = re.findall(r"CLIENT \{(.*?)\}", blk, re.S)
        ips = {x.strip() for x in re.search(r"Clients = ([^;]+);", client).group(1).split(",")}
        assert ips == K8S_NFS_CLIENTS
        assert "Access_Type = RW;" in client
