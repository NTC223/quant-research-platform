from pathlib import Path
import re
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CHARTS = REPO_ROOT / "k8s/charts"
MIRROR = "192.168.145.90:5000/"
RELEASES = {"loki": "alpha-loki", "alloy": "alpha-alloy"}


def render(chart):
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    res = subprocess.run(
        ["helm", "template", RELEASES[chart], str(CHARTS / chart), "-n", "monitoring",
         "-f", str(CHARTS / chart / "values-override.yaml")],
        capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _images(docs):
    out = []
    for d in docs:
        spec = d.get("spec", {}) if isinstance(d.get("spec"), dict) else {}
        pod = spec.get("template", {}).get("spec", {})
        for c in pod.get("containers", []) + pod.get("initContainers", []):
            out.append(c["image"])
    return out


def _loki_sts():
    (sts,) = [d for d in render("loki") if d["kind"] == "StatefulSet"]
    return sts


def _loki_config():
    (cm,) = [d for d in render("loki") if d["kind"] == "ConfigMap" and "config.yaml" in d.get("data", {})]
    return yaml.safe_load(cm["data"]["config.yaml"])


def test_loki_single_binary():
    docs = render("loki")
    assert _loki_sts()["spec"]["replicas"] == 1
    assert [d for d in docs if d["kind"] == "Deployment"] == []
    names = " ".join(d["metadata"]["name"] for d in docs)
    for part in ("gateway", "canary", "memcached", "minio", "chunks-cache", "results-cache"):
        assert part not in names, part


def test_loki_no_ingress():
    assert [d for d in render("loki") if d["kind"] == "Ingress"] == []


def test_loki_retention_and_limits():
    cfg = _loki_config()
    limits = cfg["limits_config"]
    assert limits["retention_period"] == "336h"
    assert limits["ingestion_rate_mb"] == 4 and limits["ingestion_burst_size_mb"] == 8
    assert cfg["compactor"]["retention_enabled"] is True
    assert cfg["compactor"]["delete_request_store"] == "filesystem"


def test_loki_pv_reserved_for_its_claim():
    pv = yaml.safe_load((REPO_ROOT / "k8s/infra/monitoring/loki-pv.yaml").read_text())
    sts = _loki_sts()
    (vct,) = sts["spec"]["volumeClaimTemplates"]
    assert f'{vct["metadata"]["name"]}-{sts["metadata"]["name"]}-0' == pv["spec"]["claimRef"]["name"]
    assert pv["spec"]["claimRef"]["namespace"] == "monitoring"
    assert vct["spec"]["resources"]["requests"]["storage"] == pv["spec"]["capacity"]["storage"] == "5Gi"
    assert vct["spec"]["storageClassName"] == pv["spec"]["storageClassName"] == "nfs-storage"


def test_loki_keeps_pvc_on_delete():
    policy = _loki_sts()["spec"].get("persistentVolumeClaimRetentionPolicy", {})
    assert policy.get("whenDeleted", "Retain") == "Retain"


def test_loki_lan_only():
    pod = _loki_sts()["spec"]["template"]["spec"]
    terms = pod["affinity"]["nodeAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]["nodeSelectorTerms"]
    assert terms == [{"matchExpressions": [
        {"key": "alpha.sunstack.org/site", "operator": "In", "values": ["lan"]}]}]
    assert not any(t.get("key") == "alpha.sunstack.org/site" for t in pod.get("tolerations", []))


def test_loki_images_from_local_registry():
    assert _images(render("loki")) == [f"{MIRROR}docker.io/grafana/loki:3.6.16"]


def test_loki_resources():
    pod = _loki_sts()["spec"]["template"]["spec"]
    (c,) = pod["containers"]
    assert c["resources"]["requests"]["memory"] == "256Mi"
    assert c["resources"]["limits"]["memory"] == "1Gi"


def _alloy_ds():
    (ds,) = [d for d in render("alloy") if d["kind"] == "DaemonSet"]
    return ds


def _alloy_config():
    (cm,) = [d for d in render("alloy") if d["kind"] == "ConfigMap" and "config.alloy" in d.get("data", {})]
    return cm["data"]["config.alloy"]


def _redact(line):
    for expr in re.findall(r"expression\s*=\s*`([^`]+)`", _alloy_config()):
        pat = re.compile(expr)
        assert pat.groups == 1
        line = pat.sub(lambda m: m.group(0).replace(m.group(1), "***"), line)
    return line


def test_alloy_daemonset_all_nodes():
    pod = _alloy_ds()["spec"]["template"]["spec"]
    assert {"effect": "NoSchedule", "operator": "Exists"} in pod["tolerations"]


def test_alloy_mounts_only_pod_logs():
    pod = _alloy_ds()["spec"]["template"]["spec"]
    host = {v["name"]: v["hostPath"]["path"] for v in pod["volumes"] if "hostPath" in v}
    assert list(host.values()) == ["/var/log/pods"]
    (name,) = host
    (c,) = [c for c in pod["containers"] if c["name"] == "alloy"]
    (m,) = [m for m in c["volumeMounts"] if m["name"] == name]
    assert m["readOnly"] is True and m["mountPath"] == "/var/log/pods"


def test_alloy_namespace_allowlist():
    assert re.search(r'regex\s*=\s*"auth\|ingress-nginx\|platform\|portal"\s+action\s*=\s*"keep"', _alloy_config())


def test_alloy_labels():
    labels = set(re.findall(r'target_label\s*=\s*"([a-z_]+)"', _alloy_config()))
    assert labels == {"namespace", "pod", "container", "app", "__path__"}
    assert re.search(r'stage\.label_drop\s*\{\s*values\s*=\s*\["filename",\s*"stream"\]', _alloy_config())


def test_loki_needs_no_cluster_wide_rbac():
    assert not [d for d in render("loki") if d["kind"] in ("ClusterRole", "ClusterRoleBinding")]


def test_loki_adds_no_service_name_label():
    assert _loki_config()["limits_config"]["discover_service_name"] == []


def test_alloy_installs_no_crd():
    res = subprocess.run(["helm", "template", RELEASES["alloy"], str(CHARTS / "alloy"), "-n", "monitoring", "--include-crds",
                          "-f", str(CHARTS / "alloy/values-override.yaml")], capture_output=True, text=True, check=True)
    assert "CustomResourceDefinition" not in res.stdout


def test_alloy_positions_survive_container_restart():
    pod = _alloy_ds()["spec"]["template"]["spec"]
    (c,) = [c for c in pod["containers"] if c["name"] == "alloy"]
    (m,) = [m for m in c["volumeMounts"] if m["mountPath"] == "/tmp/alloy"]
    (v,) = [v for v in pod["volumes"] if v["name"] == m["name"]]
    assert "emptyDir" in v


def test_alloy_retries_outlast_a_loki_restart():
    assert re.search(r"max_backoff_retries\s*=\s*20", _alloy_config())


def test_alloy_pushes_to_loki():
    assert "http://alpha-loki.monitoring.svc.cluster.local:3100/loki/api/v1/push" in _alloy_config()
    svc = [d for d in render("loki") if d["kind"] == "Service" and d["metadata"]["name"] == "alpha-loki"]
    assert 3100 in [p["port"] for p in svc[0]["spec"]["ports"]]


def test_alloy_uses_cri_stage():
    assert "stage.cri" in _alloy_config() and "stage.docker" not in _alloy_config()


def test_alloy_rbac_only_reads_pods():
    (role,) = [d for d in render("alloy") if d["kind"] == "ClusterRole"]
    assert role["rules"] and all(r == {"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list", "watch"]}
                                 for r in role["rules"])


def test_alloy_resources():
    (c,) = [c for c in _alloy_ds()["spec"]["template"]["spec"]["containers"] if c["name"] == "alloy"]
    assert c["resources"]["requests"]["memory"] == "64Mi"
    assert c["resources"]["limits"]["memory"] == "256Mi"


@pytest.mark.parametrize("line,secret", [
    ("GET /cb?code=abc123&x=1", "abc123"), ("GET /cb?state=s1 HTTP", "s1"), ("?session_state=ss1", "ss1"),
    ("?id_token=t1", "t1"), ("refresh_token=t2", "t2"), ("access_token=t3", "t3"), ("token=t4", "t4"),
    ('password="p1"', "p1"), ("Code=C9", "C9"),
    ('password="one two"', "two"), ('password="a&b"', "b"), ("?session_code=sc1&x=1", "sc1"),
    ('{"password":"j1"}', "j1"), ('{"access_token": "j2"}', "j2"), ("db_password=d1", "d1"),
    ("/cb%3Fcode%3Denc1%26x%3D1", "enc1"), ("/cb%26state%3Denc2", "enc2"), ("?x%3Fcode%3Dab%2Fenc3%26y", "enc3"),
])
def test_redaction_regex(line, secret):
    out = _redact(line)
    assert secret not in out and "***" in out


@pytest.mark.parametrize("line", ["grant_type=authorization_code", "status=403", "codec=x", 'type="LOGIN_ERROR"', 'code_id="c1"',
                                  '{"code":200}', "state: running", '{"token_type":"bearer"}', "redirect_uri=https%3A%2F%2Fx%2Fcb"])
def test_redaction_keeps_other_fields(line):
    assert _redact(line) == line


def _make(target):
    res = subprocess.run(["make", "-n", "-C", str(REPO_ROOT / "k8s"), target], capture_output=True, text=True, check=True)
    return res.stdout


def test_rendered_images_are_mirrored():
    recipe = _make("mirror-logging-images")
    for chart in RELEASES:
        for image in _images(render(chart)):
            assert image.startswith(MIRROR), image
            assert image.removeprefix(MIRROR) in recipe, image


def test_deploy_logging_applies_pv_first():
    out = _make("deploy-logging")
    pv = out.index("monitoring/loki-pv.yaml")
    loki = out.index("alpha-loki")
    assert pv < loki < out.index("alpha-alloy")
    assert "charts/loki/values-override.yaml" in out and "charts/alloy/values-override.yaml" in out


def test_upgrade_logging_has_no_pv():
    out = _make("upgrade-logging")
    assert "loki-pv.yaml" not in out
    assert "alpha-loki" in out and "alpha-alloy" in out


def test_grafana_has_loki_datasource():
    values = yaml.safe_load((CHARTS / "kube-prometheus-stack/values-override.yaml").read_text())
    dss = {d["name"]: d for d in values["grafana"]["datasources"]["datasources.yaml"]["datasources"]}
    assert dss["Loki"]["type"] == "loki" and dss["Loki"]["uid"] == "loki"
    assert dss["Loki"]["url"] == "http://alpha-loki.monitoring.svc.cluster.local:3100"
    assert dss["Loki"].get("isDefault") is not True
    assert dss["Prometheus"]["isDefault"] is True

