from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CHART_DIR = REPO_ROOT / "k8s" / "charts" / "kube-prometheus-stack"
VALUES = CHART_DIR / "values-override.yaml"

MIRROR = "192.168.145.90:5000/"

GRAFANA_EXCLUDE = ()


def _render() -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = [
        "helm", "template", "alpha-monitoring", str(CHART_DIR),
        "-n", "monitoring", "-f", str(VALUES),
    ]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def _of_kind(docs: list[dict], kind: str) -> list[dict]:
    return [d for d in docs if d.get("kind") == kind]


def _all_pod_specs(docs: list[dict], exclude: tuple[str, ...] = ()) -> list[tuple[str, dict]]:
    out = []
    for d in docs:
        if d.get("kind") not in ("Deployment", "DaemonSet", "StatefulSet"):
            continue
        name = d["metadata"]["name"]
        if any(x in name for x in exclude):
            continue
        out.append((name, d["spec"]["template"]["spec"]))
    return out


def _containers(pod_spec: dict) -> list[dict]:
    return list(pod_spec.get("containers", [])) + list(pod_spec.get("initContainers", []))


def _workload_container(docs: list[dict], name_part: str) -> dict:
    found = []
    for name, spec in _all_pod_specs(docs):
        if name_part in name:
            found.extend(spec["containers"])
    assert len(found) == 1, f"expected exactly 1 container in workload containing {name_part!r}, got {len(found)}"
    return found[0]


def _prometheus_cr(docs: list[dict]) -> dict:
    crs = _of_kind(docs, "Prometheus")
    assert len(crs) == 1
    return crs[0]


def test_monitoring_disabled_kinds():
    docs = _render()
    kinds = {d["kind"] for d in docs}
    for k in ("Alertmanager", "ThanosRuler", "Job", "MutatingWebhookConfiguration", "ValidatingWebhookConfiguration"):
        assert k not in kinds, f"{k} không được render"
    for d in _of_kind(docs, "DaemonSet"):
        assert "windows" not in d["metadata"]["name"]


def test_monitoring_servicemonitors_only_four():
    docs = _render()
    names = sorted(d["metadata"]["name"] for d in _of_kind(docs, "ServiceMonitor"))
    assert len(names) == 4, names
    for part in ("kubelet", "kube-state-metrics", "prometheus-node-exporter", "apiserver"):
        assert sum(part in n for n in names) == 1, (part, names)
    kubelet = next(d for d in _of_kind(docs, "ServiceMonitor") if "kubelet" in d["metadata"]["name"])
    paths = [e.get("path") for e in kubelet["spec"]["endpoints"]]
    assert "/metrics/probes" not in paths
    assert "/metrics/cadvisor" in paths
    assert "/metrics/resource" in paths
    assert set(paths) == {"/metrics/cadvisor", "/metrics/resource"}, paths


def test_monitoring_servicemonitor_intervals_60s():
    for sm in _of_kind(_render(), "ServiceMonitor"):
        for e in sm["spec"]["endpoints"]:
            assert e.get("interval") in (None, "60s"), (sm["metadata"]["name"], e.get("path"), e.get("interval"))


def test_monitoring_cadvisor_keeps_chart_drops():
    docs = _render()
    kubelet = next(d for d in _of_kind(docs, "ServiceMonitor") if "kubelet" in d["metadata"]["name"])
    cadv = next(e for e in kubelet["spec"]["endpoints"] if e.get("path") == "/metrics/cadvisor")
    relabels = cadv["metricRelabelings"]
    regexes = [r.get("regex") for r in relabels]
    assert "container_cpu_(cfs_throttled_seconds_total|load_average_10s|system_seconds_total|user_seconds_total)" in regexes
    new_drop = "container_network_.*|container_fs_.*|container_blkio_.*|container_tasks_state|container_memory_failures_total"
    assert any(
        r.get("action") == "drop" and r.get("sourceLabels") == ["__name__"] and r.get("regex") == new_drop
        for r in relabels
    )


def test_monitoring_rules_recording_only():
    docs = _render()
    groups = []
    for pr in _of_kind(docs, "PrometheusRule"):
        for g in pr["spec"]["groups"]:
            groups.append(g["name"])
            for rule in g["rules"]:
                assert "alert" not in rule, f"alert rule {rule.get('alert')} trong group {g['name']}"
    for want in ("k8s.rules.container_memory_working_set_bytes", "node.rules", "node-exporter.rules"):
        assert want in groups, (want, groups)
    for bad in ("kube-apiserver-histogram.rules", "kubelet.rules"):
        assert bad not in groups


def test_monitoring_prometheus_cr():
    spec = _prometheus_cr(_render())["spec"]
    assert spec["scrapeInterval"] == "60s"
    assert spec["evaluationInterval"] == "60s"
    assert spec["retention"] == "7d"
    assert spec["retentionSize"] == "4GB"
    pvc = spec["storage"]["volumeClaimTemplate"]["spec"]
    assert pvc["volumeName"] == "alpha-monitoring-prometheus-pv"
    assert pvc["storageClassName"] == "nfs-storage"
    assert pvc["accessModes"] == ["ReadWriteOnce"]
    assert pvc["resources"]["requests"]["storage"] == "5Gi"
    assert "disableMountSubPath" not in spec["storage"], spec["storage"]
    assert spec["resources"] == {
        "requests": {"memory": "384Mi", "cpu": "50m"},
        "limits": {"memory": "768Mi", "cpu": "500m"},
    }
    assert {"name": "regcred"} in spec["imagePullSecrets"]
    assert spec["image"].startswith("192.168.145.90:5000/quay.io/prometheus/prometheus:")


def test_monitoring_operator_reloader_args():
    docs = _render()
    c = _workload_container(docs, "operator")
    args = c["args"]
    for a in (
        "--config-reloader-memory-request=32Mi",
        "--config-reloader-memory-limit=64Mi",
        "--config-reloader-cpu-request=10m",
        "--config-reloader-cpu-limit=100m",
    ):
        assert a in args, (a, args)
    assert any(
        a.startswith("--prometheus-config-reloader=192.168.145.90:5000/quay.io/prometheus-operator/prometheus-config-reloader:")
        for a in args
    ), args


def test_monitoring_every_container_has_memory_bounds():
    docs = _render()
    specs = _all_pod_specs(docs, exclude=GRAFANA_EXCLUDE)
    assert specs
    for name, spec in specs:
        assert {"name": "regcred"} in spec.get("imagePullSecrets", []), f"{name} thiếu regcred"
        for c in _containers(spec):
            res = c.get("resources", {})
            assert res.get("requests", {}).get("memory"), f"{name}/{c['name']} thiếu requests.memory"
            assert res.get("limits", {}).get("memory"), f"{name}/{c['name']} thiếu limits.memory"


def test_monitoring_component_resources():
    docs = _render()
    op = _workload_container(docs, "operator")
    ksm = _workload_container(docs, "kube-state-metrics")
    ne = _workload_container(docs, "prometheus-node-exporter")
    assert op["resources"] == {"requests": {"memory": "64Mi", "cpu": "10m"}, "limits": {"memory": "128Mi", "cpu": "100m"}}
    assert ksm["resources"] == {"requests": {"memory": "64Mi", "cpu": "10m"}, "limits": {"memory": "128Mi", "cpu": "100m"}}
    assert ne["resources"] == {"requests": {"memory": "32Mi", "cpu": "10m"}, "limits": {"memory": "64Mi", "cpu": "100m"}}


def test_monitoring_all_images_mirrored():
    docs = _render()
    images = [_prometheus_cr(docs)["spec"]["image"]]
    for name, spec in _all_pod_specs(docs, exclude=GRAFANA_EXCLUDE):
        for c in _containers(spec):
            images.append(c["image"])
            for a in c.get("args", []) or []:
                if a.startswith("--prometheus-config-reloader="):
                    images.append(a.split("=", 1)[1])
    assert len(images) >= 5
    for img in images:
        assert img.startswith(MIRROR), img


def _grafana_deploy(docs: list[dict]) -> dict:
    found = [d for d in _of_kind(docs, "Deployment") if d["metadata"]["name"] == "alpha-monitoring-grafana"]
    assert len(found) == 1
    return found[0]


def _grafana_containers(docs: list[dict]) -> dict[str, dict]:
    spec = _grafana_deploy(docs)["spec"]["template"]["spec"]
    return {c["name"]: c for c in _containers(spec)}


def test_monitoring_grafana_no_datasource_sidecar():
    names = _grafana_containers(_render())
    assert "grafana-sc-datasources" not in names, list(names)
    assert "grafana-sc-dashboard" in names, list(names)


def test_monitoring_grafana_admin_from_secret():
    docs = _render()
    env = {e["name"]: e for e in _grafana_containers(docs)["grafana"].get("env", [])}
    for var, key in (("GF_SECURITY_ADMIN_USER", "admin-user"), ("GF_SECURITY_ADMIN_PASSWORD", "admin-password")):
        ref = env[var]["valueFrom"]["secretKeyRef"]
        assert ref["name"] == "grafana-admin", (var, ref)
        assert ref["key"] == key, (var, ref)
    for sec in _of_kind(docs, "Secret"):
        assert "admin-password" not in (sec.get("data") or {}), sec["metadata"]["name"]
        assert "admin-password" not in (sec.get("stringData") or {}), sec["metadata"]["name"]


def test_monitoring_grafana_stateless():
    docs = _render()
    assert not _of_kind(docs, "PersistentVolumeClaim")
    vols = {v["name"]: v for v in _grafana_deploy(docs)["spec"]["template"]["spec"].get("volumes", [])}
    if "storage" in vols:
        assert "emptyDir" in vols["storage"], vols["storage"]


def _prometheus_service_name(docs: list[dict]) -> str:
    cands = []
    for s in _of_kind(docs, "Service"):
        ports = [p.get("port") for p in s["spec"].get("ports", [])]
        sel = s["spec"].get("selector") or {}
        if 9090 in ports and sel.get("app.kubernetes.io/name") == "prometheus":
            cands.append(s["metadata"]["name"])
    assert len(cands) == 1, cands
    return cands[0]


def test_monitoring_grafana_datasource_url_matches_service():
    docs = _render()
    svc = _prometheus_service_name(docs)
    found = []
    for d in docs:
        if d.get("kind") not in ("ConfigMap", "Secret"):
            continue
        if d["metadata"]["name"] != "alpha-monitoring-grafana":
            continue
        for k, v in (d.get("data") or {}).items():
            if k == "datasources.yaml":
                found.append(yaml.safe_load(v))
        for k, v in (d.get("stringData") or {}).items():
            if k == "datasources.yaml":
                found.append(yaml.safe_load(v))
    assert len(found) == 1, found
    dss = found[0]["datasources"]
    assert [d["name"] for d in dss] == ["Prometheus", "Loki"], dss
    assert [d["name"] for d in dss if d.get("isDefault")] == ["Prometheus"]
    ds = dss[0]
    assert ds["type"] == "prometheus"
    assert ds["isDefault"] is True
    assert ds["url"] == f"http://{svc}.monitoring.svc.cluster.local:9090"
    assert ds["jsonData"]["timeInterval"] == _prometheus_cr(docs)["spec"]["scrapeInterval"]


def test_monitoring_grafana_ini():
    docs = _render()
    cm = next(d for d in _of_kind(docs, "ConfigMap") if d["metadata"]["name"] == "alpha-monitoring-grafana")
    ini = cm["data"]["grafana.ini"]
    assert "root_url = https://grafana.sunstack.org" in ini, ini
    assert "reporting_enabled = false" in ini, ini
    assert "check_for_updates = false" in ini, ini


def test_monitoring_grafana_service():
    docs = _render()
    svc = next(d for d in _of_kind(docs, "Service") if d["metadata"]["name"] == "alpha-monitoring-grafana")
    assert [p["port"] for p in svc["spec"]["ports"]] == [80]


def test_monitoring_grafana_resources():
    cs = _grafana_containers(_render())
    assert cs["grafana"]["resources"] == {
        "requests": {"memory": "192Mi", "cpu": "100m"},
        "limits": {"memory": "512Mi", "cpu": "1000m"},
    }
    assert cs["grafana-sc-dashboard"]["resources"] == {
        "requests": {"memory": "64Mi", "cpu": "10m"},
        "limits": {"memory": "128Mi", "cpu": "100m"},
    }


def test_monitoring_no_helm_test_pod():
    for d in _of_kind(_render(), "Pod"):
        assert "test" not in d["metadata"]["name"], d["metadata"]["name"]
