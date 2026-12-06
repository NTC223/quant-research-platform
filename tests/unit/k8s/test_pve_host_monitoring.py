import base64
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
MANIFEST = K8S_DIR / "infra/monitoring/pve-host.yaml"
PROXMOX = K8S_DIR / "infra/proxmox"
ALERTS = {"PveThinPoolHigh", "PveThinPoolCritical", "PveThinPoolMetadataHigh", "PveHostExporterDown", "PveMetricsStale"}

LVS = """  data|pve|876444336128|twi-aotz--||27.62|2.28
  root|pve|103079215104|-wi-ao----|||
  swap|pve|8589934592|-wi-ao----|||
  vm-190-disk-0|pve|21474836480|Vwi-aotz--|data|66.94|
  vm-190-disk-1|pve|42949672960|Vwi-aotz--|data|0.01|
  vm-195-disk-0|pve|64424509440|Vwi-aotz--|data|88.50|
  other|vg2|1000|Vwi-a-tz--|pool2|5.00|
"""


def _docs():
    return [d for d in yaml.safe_load_all(MANIFEST.read_text()) if d]


def _one(kind):
    (d,) = [d for d in _docs() if d["kind"] == kind]
    return d


def _exporter():
    spec = importlib.util.spec_from_file_location("pve_textfile_exporter", PROXMOX / "pve_textfile_exporter.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _metrics(text):
    out = {}
    for line in text.splitlines():
        if line and not line.startswith("#"):
            name, value = line.rsplit(" ", 1)
            out[name] = float(value)
    return out


def test_render_thin_pool_metrics():
    m = _metrics(_exporter().render(LVS, now=1793000000))
    gib = 1024 ** 3
    assert m['pve_thinpool_data_percent{pool="pve/data"}'] == 27.62
    assert m['pve_thinpool_metadata_percent{pool="pve/data"}'] == 2.28
    assert m['pve_thinpool_size_bytes{pool="pve/data"}'] == 876444336128
    assert m['pve_thinpool_provisioned_bytes{pool="pve/data"}'] == 120 * gib
    assert m["pve_collector_last_success_timestamp_seconds"] == 1793000000


def test_render_ignores_other_pools_and_thick_lvs():
    m = _metrics(_exporter().render(LVS, now=1))
    assert [k for k in m if k.startswith("pve_thinpool_data_percent")] == ['pve_thinpool_data_percent{pool="pve/data"}']


def test_render_without_thin_pool_fails_loudly():
    with pytest.raises(ValueError, match="thin pool"):
        _exporter().render("  root|pve|1|-wi-ao----|||\n", now=1)


def test_service_has_no_selector_and_endpoints_point_to_pve():
    svc, ep = _one("Service"), _one("Endpoints")
    assert svc["metadata"]["namespace"] == ep["metadata"]["namespace"] == "monitoring"
    assert "selector" not in svc["spec"] and ep["metadata"]["name"] == svc["metadata"]["name"]
    (subset,) = ep["subsets"]
    assert {a["ip"]: a.get("hostname") for a in subset["addresses"]} == {"192.168.145.2": "pve"}
    (sport,), (eport,) = svc["spec"]["ports"], subset["ports"]
    assert sport["port"] == eport["port"] == 9100 and sport["name"] == eport["name"]


def test_servicemonitor_selected_by_prometheus():
    sm, svc = _one("ServiceMonitor"), _one("Service")
    assert sm["metadata"]["labels"]["release"] == "alpha-monitoring"
    for k, v in sm["spec"]["selector"]["matchLabels"].items():
        assert svc["metadata"]["labels"][k] == v
    (ep,) = sm["spec"]["endpoints"]
    assert ep["port"] == svc["spec"]["ports"][0]["name"] and ep.get("interval") in (None, "60s")
    (rl,) = [r for r in ep["relabelings"] if r.get("targetLabel") == "instance"]
    assert rl["sourceLabels"] == ["__meta_kubernetes_endpoint_hostname"]


def test_prometheusrule_thresholds_and_metrics():
    pr = _one("PrometheusRule")
    assert pr["metadata"]["labels"]["release"] == "alpha-monitoring"
    rules = {r["alert"]: r for g in pr["spec"]["groups"] for r in g["rules"]}
    assert set(rules) == ALERTS
    assert "pve_thinpool_data_percent" in rules["PveThinPoolHigh"]["expr"] and "> 85" in rules["PveThinPoolHigh"]["expr"]
    assert rules["PveThinPoolHigh"]["labels"]["severity"] == "warning"
    assert "pve_thinpool_data_percent" in rules["PveThinPoolCritical"]["expr"] and "> 95" in rules["PveThinPoolCritical"]["expr"]
    assert rules["PveThinPoolCritical"]["labels"]["severity"] == "critical"
    assert "pve_thinpool_metadata_percent" in rules["PveThinPoolMetadataHigh"]["expr"]
    assert "up{" in rules["PveHostExporterDown"]["expr"] or "absent(" in rules["PveHostExporterDown"]["expr"]
    assert "pve_collector_last_success_timestamp_seconds" in rules["PveMetricsStale"]["expr"]
    for r in rules.values():
        assert "pool" in r["annotations"]["summary"] or "Proxmox" in r["annotations"]["summary"]


def test_collector_writes_every_metric_the_alerts_read():
    pr = _one("PrometheusRule")
    src = (PROXMOX / "pve_textfile_exporter.py").read_text()
    for g in pr["spec"]["groups"]:
        for r in g["rules"]:
            for tok in r["expr"].replace("(", " ").replace(")", " ").replace("{", " ").split():
                if tok.startswith("pve_") and tok != "pve_host_node_exporter":
                    assert tok in src, (r["alert"], tok)


def test_systemd_units_run_exporter_every_minute_and_node_exporter_binds_vmbr1():
    timer = (PROXMOX / "pve-textfile-exporter.timer").read_text()
    service = (PROXMOX / "pve-textfile-exporter.service").read_text()
    assert "OnUnitActiveSec=60" in timer and "OnBootSec=" in timer
    assert "pve_textfile_exporter.py" in service and "Type=oneshot" in service
    defaults = (PROXMOX / "prometheus-node-exporter.default").read_text()
    assert "--web.listen-address=192.168.145.2:9100" in defaults
    assert "--collector.textfile.directory=" in defaults


def _kps_grafana_rules():
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    chart = K8S_DIR / "charts/kube-prometheus-stack"
    res = subprocess.run(["helm", "template", "alpha-monitoring", str(chart), "-n", "monitoring",
                          "-f", str(chart / "values-override.yaml")],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    for d in yaml.safe_load_all(res.stdout):
        if not d or d["kind"] not in ("ConfigMap", "Secret") or not d["metadata"]["name"].startswith("alpha-monitoring-grafana"):
            continue
        for k, v in (d.get("data") or {}).items():
            if k == "rules.yaml":
                return yaml.safe_load(base64.b64decode(v).decode() if d["kind"] == "Secret" else v)
    raise AssertionError("không thấy rules.yaml của Grafana")


def test_grafana_forwards_the_pve_alerts():
    rules = _kps_grafana_rules()
    (rule,) = [r for g in rules["groups"] for r in g["rules"] if r["uid"] == "infra-alerts-forward"]
    (q,) = [d for d in rule["data"] if d.get("datasourceUid") == "prometheus"]
    for a in ALERTS:
        assert a in q["model"]["expr"], a


@pytest.mark.parametrize("target", ["deploy-monitoring", "upgrade-monitoring"])
def test_make_targets_apply_manifest(target):
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target], capture_output=True, text=True, check=True)
    assert "infra/monitoring/pve-host.yaml" in res.stdout


UNSUPPORTED = 18446744073709551615
GIB = 1024 ** 3
VMS = [
    {"vmid": 195, "name": "k8s-master-1", "stats": {"stat-total-memory": 8331317248, "stat-available-memory": 4911366144,
                                                    "stat-free-memory": 416935936, "stat-disk-caches": 4295536640},
     "last_update": 1793098414},
    {"vmid": 198, "name": "gitlab", "stats": {"stat-total-memory": 4 * GIB, "stat-available-memory": 134 * 1024 * 1024,
                                              "stat-free-memory": 100 * 1024 * 1024, "stat-disk-caches": 200 * 1024 * 1024},
     "last_update": 1793098400},
]


def test_render_vm_memory_metrics():
    m = _metrics(_exporter().render_vms(VMS))
    lbl = '{vmid="195",name="k8s-master-1"}'
    assert m["pve_vm_memory_total_bytes" + lbl] == 8331317248
    assert m["pve_vm_memory_available_bytes" + lbl] == 4911366144
    assert m["pve_vm_memory_free_bytes" + lbl] == 416935936
    assert m["pve_vm_memory_cache_bytes" + lbl] == 4295536640
    assert m["pve_vm_balloon_last_update_timestamp_seconds" + lbl] == 1793098414
    assert m["pve_vm_memory_available_bytes" + '{vmid="198",name="gitlab"}'] == 134 * 1024 * 1024
    assert m["pve_vm_stats_vms"] == 2


def test_render_vm_memory_skips_unsupported_stats():
    vm = {"vmid": 190, "name": "registry", "last_update": 1,
          "stats": {"stat-total-memory": GIB, "stat-available-memory": UNSUPPORTED, "stat-free-memory": 1, "stat-disk-caches": 2}}
    m = _metrics(_exporter().render_vms([vm]))
    assert not [k for k in m if k.startswith("pve_vm_memory_available_bytes")]
    assert m['pve_vm_memory_total_bytes{vmid="190",name="registry"}'] == GIB


def test_render_vm_memory_with_no_vms_reports_zero_collected():
    assert _metrics(_exporter().render_vms([])) == {"pve_vm_stats_vms": 0.0}


def test_parse_guest_stats_reply():
    reply = {"return": {"stats": {"stat-total-memory": 5, "stat-available-memory": 3}, "last-update": 77}}
    assert _exporter().parse_guest_stats(reply) == ({"stat-total-memory": 5, "stat-available-memory": 3}, 77)
    assert _exporter().parse_guest_stats({"return": {"stats": {}, "last-update": -1}}) is None


DASHBOARD = K8S_DIR / "infra/monitoring/pve-vm-dashboard.yaml"


def _dashboard():
    (cm,) = [d for d in yaml.safe_load_all(DASHBOARD.read_text()) if d]
    assert cm["kind"] == "ConfigMap" and cm["metadata"]["namespace"] == "monitoring"
    assert cm["metadata"]["labels"]["grafana_dashboard"] == "1"
    (key,) = cm["data"]
    import json
    return json.loads(cm["data"][key])


def test_dashboard_is_valid_and_uses_only_exported_metrics():
    import json
    dash = _dashboard()
    assert dash["uid"] == "pve-vm-memory" and dash["title"] and dash["panels"]
    assert len({p["id"] for p in dash["panels"]}) == len(dash["panels"])
    src = (PROXMOX / "pve_textfile_exporter.py").read_text()
    exprs = [t["expr"] for p in dash["panels"] for t in p.get("targets", [])]
    assert exprs
    import re
    for e in exprs:
        for metric in re.findall(r"\bpve_[a-z_]+\b", e):
            assert metric in src, (metric, e)
    for p in dash["panels"]:
        for t in p.get("targets", []):
            assert t["datasource"]["uid"] == "prometheus"
    json.dumps(dash)


def test_dashboard_shows_real_available_ram_and_thin_pool_with_alert_thresholds():
    dash = _dashboard()
    text = json_text = __import__("json").dumps(dash)
    assert "pve_vm_memory_available_bytes" in text and "pve_vm_memory_total_bytes" in text
    assert "pve_vm_memory_free_bytes" not in " ".join(t["expr"] for p in dash["panels"] for t in p.get("targets", []) if "% " in p["title"])
    pool = [p for p in dash["panels"] if any("pve_thinpool_data_percent" in t["expr"] for t in p.get("targets", []))]
    assert pool
    steps = {s["value"] for s in pool[0]["fieldConfig"]["defaults"]["thresholds"]["steps"] if s["value"] is not None}
    assert {85, 95} <= steps


@pytest.mark.parametrize("target", ["deploy-monitoring", "upgrade-monitoring"])
def test_make_targets_apply_dashboard(target):
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target], capture_output=True, text=True, check=True)
    assert "infra/monitoring/pve-vm-dashboard.yaml" in res.stdout
