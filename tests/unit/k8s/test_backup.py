import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
INFRA = K8S_DIR / "infra"


def _make_n_args(target, *args):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target, *args],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def _docs(path):
    return [d for d in yaml.safe_load_all(Path(path).read_text()) if d]


def test_backup_namespaces_declared():
    names = {d["metadata"]["name"] for d in _docs(INFRA / "namespaces.yaml") if d["kind"] == "Namespace"}
    assert {"backup", "velero"} <= names


BACKUP_EXTERNAL_SECRETS = {
    ("backup-aws-etcd", "backup"): "backup/aws-etcd",
    ("backup-heartbeat", "backup"): "backup/heartbeat",
    ("velero-aws", "velero"): "backup/aws-velero",
    ("backup-heartbeat", "velero"): "backup/heartbeat",
    ("vault-snapshot-token", "vault"): "backup/vault-snapshot-token",
}


def _backup_es():
    return {(d["metadata"]["name"], d["metadata"]["namespace"]): d
            for d in _docs(INFRA / "external-secrets/backup.yaml") if d["kind"] == "ExternalSecret"}


def test_backup_external_secrets():
    es = _backup_es()
    assert set(es) == set(BACKUP_EXTERNAL_SECRETS)
    for k, key in BACKUP_EXTERNAL_SECRETS.items():
        spec = es[k]["spec"]
        assert spec["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}, k
        assert spec["target"]["name"] == k[0] and spec["target"]["creationPolicy"] == "Owner", k
        keys = [x["extract"]["key"] for x in spec.get("dataFrom", [])] + \
               [x["remoteRef"]["key"] for x in spec.get("data", [])]
        assert keys and set(keys) == {key}, k


def test_velero_aws_secret_templated_as_credentials_file():
    tpl = _backup_es()[("velero-aws", "velero")]["spec"]["target"]["template"]["data"]
    assert set(tpl) == {"cloud"}
    assert "aws_access_key_id" in tpl["cloud"] and "aws_secret_access_key" in tpl["cloud"]
    assert tpl["cloud"].lstrip().startswith("[default]")


def test_backup_secrets_target():
    out = _make_n_args("backup-secrets")
    for path in ("backup/aws-etcd", "backup/aws-velero", "backup/heartbeat"):
        assert f"kv-put.sh {path}" in out
    for name in ("AWS_ACCESS_KEY_ETCD", "AWS_SECRET_KEY_ETCD", "AWS_ACCESS_KEY_VELERO", "AWS_SECRET_KEY_VELERO",
                 "BACKUP_ETCD_PING_URL", "BACKUP_VELERO_PING_URL"):
        assert name in out
    for minio_var in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        assert f'os.environ["{minio_var}"]' not in out and f"${minio_var}" not in out
    assert "echo $AWS" not in out and "echo \"$AWS" not in out


def test_setup_infra_regcred_new_namespaces():
    out = _make_n_args("setup-infra")
    assert " backup " in out and " velero" in out


def test_backup_regcred_target():
    out = _make_n_args("backup-regcred")
    assert "-n platform get secret regcred -o json" in out
    assert "for ns in backup velero" in out


def test_apply_external_secrets_backup_target():
    out = _make_n_args("apply-external-secrets-backup")
    assert "external-secrets/backup.yaml" in out
    assert "externalsecret backup-aws-etcd" in out and "externalsecret velero-aws" in out
    assert "wait --for=condition=Ready externalsecret vault-snapshot-token" not in out


REGISTRY = "192.168.145.90:5000/"


def _render(chart, release, ns, *values):
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = ["helm", "template", release, str(K8S_DIR / "charts" / chart), "-n", ns]
    for v in values:
        cmd += ["-f", str(K8S_DIR / "charts" / chart / v)]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _one(docs, kind, name):
    (d,) = [d for d in docs if d["kind"] == kind and d["metadata"]["name"] == name]
    return d


def _etcd_cronjob():
    return _one(_render("backup", "alpha-backup", "backup"), "CronJob", "etcd-snapshot")


def _script(container):
    return " ".join(container.get("command", []) + container.get("args", []))


def test_etcd_cronjob_schedule_and_catchup():
    s = _etcd_cronjob()["spec"]
    assert s["schedule"] == "0 */6 * * *"
    assert s["concurrencyPolicy"] == "Forbid"
    assert s["startingDeadlineSeconds"] == 21600
    assert s["successfulJobsHistoryLimit"] == 3 and s["failedJobsHistoryLimit"] == 3
    assert s["jobTemplate"]["spec"]["backoffLimit"] == 2


def test_etcd_cronjob_placement():
    pod = _etcd_cronjob()["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    assert pod["nodeSelector"] == {"kubernetes.io/hostname": "k8s-master-1"}
    assert {"key": "node-role.kubernetes.io/control-plane", "operator": "Exists", "effect": "NoSchedule"} \
        in pod["tolerations"]
    assert pod["hostNetwork"] is True
    (certs,) = [v for v in pod["volumes"] if v.get("hostPath", {}).get("path") == "/etc/kubernetes/pki/etcd"]
    for c in pod["initContainers"] + pod["containers"]:
        assert c["image"].startswith(REGISTRY), c["name"]
        for m in c.get("volumeMounts", []):
            if m["name"] == certs["name"]:
                assert m["readOnly"] is True, c["name"]


def test_etcd_status_check_before_upload():
    pod = _etcd_cronjob()["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    save, status = pod["initContainers"]
    s = _script(save)
    assert "snapshot save" in s and "https://127.0.0.1:2379" in s
    for f in ("--cacert=/etc/kubernetes/pki/etcd/ca.crt",
              "--cert=/etc/kubernetes/pki/etcd/healthcheck-client.crt",
              "--key=/etc/kubernetes/pki/etcd/healthcheck-client.key"):
        assert f in s
    assert "snapshot status" in _script(status)


def test_ping_only_after_upload():
    (main,) = _etcd_cronjob()["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"]
    s = _script(main)
    assert "set -eu" in s
    assert "--checksum-algorithm SHA256" in s
    assert "s3://" in s and "/etcd/etcd-" in s
    assert s.index("ETCD_PING_URL") > s.index("aws s3 cp")
    env = {e["name"]: e for e in main["env"]}
    assert env["AWS_ACCESS_KEY_ID"]["valueFrom"]["secretKeyRef"] == {"name": "backup-aws-etcd", "key": "AWS_ACCESS_KEY_ID"}
    assert env["AWS_SECRET_ACCESS_KEY"]["valueFrom"]["secretKeyRef"]["name"] == "backup-aws-etcd"
    assert env["ETCD_PING_URL"]["valueFrom"]["secretKeyRef"] == {"name": "backup-heartbeat", "key": "ETCD_PING_URL"}
    assert env["AWS_DEFAULT_REGION"]["value"] == "ap-southeast-1"
    assert env["S3_BUCKET"]["value"] == "sunstack-k8s-backup-7f3b"


def test_backup_prometheus_rules():
    rule = _one(_render("backup", "alpha-backup", "backup"), "PrometheusRule", "backup-alerts")
    assert rule["metadata"]["labels"]["release"] == "alpha-monitoring"
    alerts = {r["alert"]: r["expr"] for g in rule["spec"]["groups"] for r in g["rules"]}
    assert set(alerts) == {"EtcdBackupStale", "VeleroBackupStale", "VeleroBackupFailed"}
    assert "kube_cronjob_status_last_successful_time" in alerts["EtcdBackupStale"]
    assert "12 * 3600" in alerts["EtcdBackupStale"]
    assert 'velero_backup_last_successful_timestamp{schedule="velero-daily"}' in alerts["VeleroBackupStale"]
    assert "36 * 3600" in alerts["VeleroBackupStale"]
    assert "velero_backup_failure_total" in alerts["VeleroBackupFailed"]
    assert "velero_backup_partial_failure_total" in alerts["VeleroBackupFailed"]


def test_deploy_backup_target():
    out = _make_n_args("deploy-backup")
    assert "helm upgrade --install alpha-backup" in out
    assert "--namespace backup" in out


def test_mirror_backup_images_etcd_awscli():
    out = _make_n_args("mirror-backup-images", "DOCKER_OK=1")
    assert "registry.k8s.io/etcd:3.5.15-0" in out
    assert "amazon/aws-cli:2.37.6" in out


def test_backup_snapshot_policy_minimal():
    import re
    text = (INFRA / "vault/policy-backup-snapshot.hcl").read_text()
    body = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    paths = re.findall(r'path\s+"([^"]+)"\s*\{([^}]*)\}', body)
    assert paths == [("sys/storage/raft/snapshot", paths[0][1])]
    assert re.findall(r'"(\w+)"', paths[0][1]) == ["read"]


def test_vault_backup_token_target():
    out = _make_n_args("vault-backup-token")
    assert "vault policy write backup-snapshot -" in out and "policy-backup-snapshot.hcl" in out
    assert "token create -orphan -period=768h -policy=backup-snapshot -field=token" in out
    assert "vault kv put secret/backup/vault-snapshot-token token=-" in out
    assert "kv-put.sh backup/vault-snapshot-token" not in out
    assert "vault kv get secret/backup/vault-snapshot-token" in out


import json


def _pod_of(docs, kind, name):
    return _one(docs, kind, name)["spec"]["template"]


def _postgres_pod():
    return _pod_of(_render("platform", "alpha-platform", "platform"), "StatefulSet", "postgres")


def _vault_pod():
    return _pod_of(_render("vault", "vault", "vault", "values-override.yaml"), "StatefulSet", "vault")


def _minio_pod():
    docs = _render("data", "alpha-data", "data")
    (d,) = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "alpha-data-minio"]
    return d["spec"]["template"]


def _hook_cmd(ann):
    cmd = json.loads(ann["pre.hook.backup.velero.io/command"])
    assert cmd[:2] == ["/bin/sh", "-c"]
    return cmd[2]


def _mount(pod, container, volume):
    (c,) = [c for c in pod["spec"]["containers"] if c["name"] == container]
    (m,) = [m for m in c["volumeMounts"] if m["name"] == volume]
    return m


def test_postgres_pgdump_volume_and_hook():
    pod = _postgres_pod()
    vols = {v["name"]: v for v in pod["spec"]["volumes"]}
    assert "emptyDir" in vols["pgdump"]
    assert _mount(pod, "postgres", "pgdump")["mountPath"] == "/backup/pgdump"
    ann = pod["metadata"]["annotations"]
    assert ann["pre.hook.backup.velero.io/container"] == "postgres"
    assert ann["pre.hook.backup.velero.io/on-error"] == "Fail"
    assert ann["backup.velero.io/backup-volumes"] == "pgdump"
    assert ann["pre.hook.backup.velero.io/timeout"] in ("30m", "60m")
    assert 'pg_dumpall -U "$POSTGRES_USER"' in _hook_cmd(ann)


def test_vault_raftsnap_volume_and_hook():
    pod = _vault_pod()
    vols = {v["name"]: v for v in pod["spec"]["volumes"]}
    assert "emptyDir" in vols["raftsnap"]
    assert _mount(pod, "vault", "raftsnap")["mountPath"] == "/backup/raftsnap"
    assert _mount(pod, "vault", "vault-snapshot-token")["mountPath"] == "/vault/backup-token"
    ann = pod["metadata"]["annotations"]
    assert ann["pre.hook.backup.velero.io/container"] == "vault"
    assert ann["pre.hook.backup.velero.io/on-error"] == "Fail"
    assert ann["backup.velero.io/backup-volumes"] == "raftsnap"
    cmd = _hook_cmd(ann)
    assert "VAULT_TOKEN=" in cmd and "/vault/backup-token/token" in cmd
    assert cmd.index("vault token renew") < cmd.index("vault operator raft snapshot save")


def test_vault_token_volume_optional():
    vols = {v["name"]: v for v in _vault_pod()["spec"]["volumes"]}
    assert vols["vault-snapshot-token"]["secret"] == {"secretName": "vault-snapshot-token", "optional": True}


@pytest.mark.parametrize("pod_fn,final", [(_postgres_pod, "/backup/pgdump/all.sql"),
                                          (_vault_pod, "/backup/raftsnap/vault.snap")])
def test_hooks_write_tmp_then_mv(pod_fn, final):
    cmd = _hook_cmd(pod_fn()["metadata"]["annotations"])
    assert cmd.startswith("set -eu")
    assert f"{final}.tmp" in cmd and f"mv {final}.tmp {final}" in cmd
    assert cmd.index(f"{final}.tmp") < cmd.index(f"mv {final}.tmp")


def test_minio_backup_annotation():
    pod = _minio_pod()
    assert pod["metadata"]["annotations"]["backup.velero.io/backup-volumes"] == "export"
    assert "export" in {v["name"] for v in pod["spec"]["volumes"]}


def _velero_docs():
    return _render("velero", "velero", "velero", "values-override.yaml")


def test_velero_values():
    docs = _velero_docs()
    sched = _one(docs, "Schedule", "velero-daily")["spec"]
    assert sched["schedule"] == "0 19 * * *"
    t = sched["template"]
    assert t["ttl"] == "336h0m0s" or t["ttl"] == "336h"
    assert sorted(t["includedNamespaces"]) == ["airflow", "data", "monitoring", "platform", "vault"]
    assert t["defaultVolumesToFsBackup"] is False
    ds = _one(docs, "DaemonSet", "node-agent")["spec"]["template"]["spec"]
    assert ds["nodeSelector"] == {"alpha.sunstack.org/site": "lan"}
    assert ds["containers"][0]["resources"]["limits"]
    bsl = _one(docs, "BackupStorageLocation", "default")["spec"]
    assert bsl["provider"] == "aws" and bsl["default"] is True
    assert bsl["objectStorage"] == {"bucket": "sunstack-k8s-backup-7f3b", "prefix": "velero"}
    assert bsl["config"]["region"] == "ap-southeast-1"
    assert not [d for d in docs if d["kind"] == "VolumeSnapshotLocation"]
    dep = _one(docs, "Deployment", "velero")["spec"]["template"]["spec"]
    assert {"name": "regcred"} in dep["imagePullSecrets"]
    creds = [v for v in dep["volumes"] if v["name"] == "cloud-credentials"]
    assert creds and creds[0]["secret"]["secretName"] == "velero-aws"
    sm = _one(docs, "ServiceMonitor", "velero")
    assert sm["metadata"]["labels"]["release"] == "alpha-monitoring"
    for d in docs:
        spec = d.get("spec", {}).get("template", {}).get("spec") or \
               d.get("spec", {}).get("jobTemplate", {}).get("spec", {}).get("template", {}).get("spec")
        if not spec:
            continue
        for c in spec.get("initContainers", []) + spec.get("containers", []):
            assert c["image"].startswith(REGISTRY), (d["metadata"]["name"], c["image"])


def test_velero_schedule_name_matches_alert_label():
    rule = _one(_render("backup", "alpha-backup", "backup"), "PrometheusRule", "backup-alerts")
    exprs = " ".join(r["expr"] for g in rule["spec"]["groups"] for r in g["rules"])
    names = {d["metadata"]["name"] for d in _velero_docs() if d["kind"] == "Schedule"}
    assert names == {"velero-daily"}
    assert 'schedule="velero-daily"' in exprs


def _heartbeat_docs():
    return [d for d in _render("backup", "alpha-backup", "backup") if d["metadata"].get("namespace") == "velero"]


def test_velero_heartbeat_cronjob():
    docs = _heartbeat_docs()
    cj = _one(docs, "CronJob", "velero-heartbeat")["spec"]
    assert cj["schedule"] == "0 21 * * *" and cj["concurrencyPolicy"] == "Forbid"
    role = _one(docs, "Role", "velero-heartbeat")
    assert role["rules"][0] == {"apiGroups": ["velero.io"], "resources": ["backups"], "verbs": ["get", "list"]}
    assert all(r["verbs"] == ["get", "list"] for r in role["rules"])
    (c,) = cj["jobTemplate"]["spec"]["template"]["spec"]["containers"]
    assert c["image"].startswith(REGISTRY)
    env = {e["name"]: e for e in c["env"]}
    assert env["VELERO_PING_URL"]["valueFrom"]["secretKeyRef"] == {"name": "backup-heartbeat", "key": "VELERO_PING_URL"}


HEARTBEAT = K8S_DIR / "charts/backup/files/velero-heartbeat.sh"
NOW = 1792036800


def _backup(phase, completed, created, name=None):
    b = {"metadata": {"name": name or f"velero-daily-{created}", "creationTimestamp": created}, "status": {"phase": phase}}
    if completed:
        b["status"]["completionTimestamp"] = completed
    return b


def _pvbs(n, phase="Completed"):
    return [{"metadata": {"name": f"pvb-{i}"}, "status": {"phase": phase}} for i in range(n)]


@pytest.mark.parametrize("items,pinged,rc", [
    ([_backup("Completed", "2026-10-14T19:05:00Z", "2026-10-14T19:00:00Z")], True, 0),
    ([_backup("PartiallyFailed", "2026-10-14T19:05:00Z", "2026-10-14T19:00:00Z")], False, 1),
    ([_backup("Completed", "2026-10-13T17:59:00Z", "2026-10-13T17:50:00Z")], False, 1),
    ([], False, 1),
    ([_backup("Completed", "2026-10-13T19:05:00Z", "2026-10-13T19:00:00Z"),
      _backup("Failed", "2026-10-14T19:01:00Z", "2026-10-14T19:00:00Z")], False, 1),
    ([_backup("Completed", "2026-10-14T19:05:00Z", "2026-10-14T19:00:00Z"),
      _backup("InProgress", None, "2026-10-14T20:59:00Z")], True, 0),
])
def test_velero_heartbeat_script(tmp_path, items, pinged, rc, pvbs=None):
    if shutil.which("docker") is None:
        pytest.skip("docker not found on host")
    assert HEARTBEAT.is_file(), f"{HEARTBEAT} phải là file"
    import json as _json
    (tmp_path / "backups.json").write_text(_json.dumps({"items": items}))
    (tmp_path / "pvbs.json").write_text(_json.dumps({"items": _pvbs(3) if pvbs is None else pvbs}))
    (tmp_path / "kubectl").write_text(
        "#!/bin/sh\ncase \"$*\" in *podvolumebackups*) cat /t/pvbs.json ;; *) cat /t/backups.json ;; esac\n")
    (tmp_path / "curl").write_text("#!/bin/sh\necho \"$*\" >> /t/pinged\n")
    for f in ("kubectl", "curl"):
        (tmp_path / f).chmod(0o755)
    tmp_path.chmod(0o777)
    res = subprocess.run(
        ["docker", "run", "--rm", "-v", f"{tmp_path}:/t", "-v", f"{HEARTBEAT}:/hb.sh:ro",
         "-e", "PATH=/t:/usr/bin:/bin", "-e", f"NOW={NOW}", "-e", "NAMESPACE=velero",
         "-e", "VELERO_PING_URL=https://hc/x", "--entrypoint", "/bin/sh", "alpine/k8s:1.30.14", "/hb.sh"],
        capture_output=True, text=True)
    assert res.returncode == rc, res.stdout + res.stderr
    assert (tmp_path / "pinged").exists() is pinged


def test_deploy_velero_target():
    out = _make_n_args("deploy-velero")
    assert "--namespace velero" in out
    assert "velero/values-override.yaml" in out


def test_mirror_backup_images_velero():
    out = _make_n_args("mirror-backup-images", "DOCKER_OK=1")
    for img in ("velero/velero:v1.18.2", "velero/velero-plugin-for-aws:v1.14.4",
                "registry.k8s.io/kubectl:v1.30.14", "alpine/k8s:1.30.14"):
        assert img in out


import base64

BACKUP_ALERTS = ("EtcdBackupStale", "VeleroBackupStale", "VeleroBackupFailed")


def _kps_docs():
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    chart = K8S_DIR / "charts/kube-prometheus-stack"
    res = subprocess.run(["helm", "template", "alpha-monitoring", str(chart), "-n", "monitoring",
                          "-f", str(chart / "values-override.yaml")],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _grafana_files(docs):
    out = {}
    for d in docs:
        if d["kind"] not in ("ConfigMap", "Secret") or not d["metadata"]["name"].startswith("alpha-monitoring-grafana"):
            continue
        for k, v in (d.get("data") or {}).items():
            if d["kind"] == "Secret":
                v = base64.b64decode(v).decode()
            out[k] = v
        out.update(d.get("stringData") or {})
    return out


def test_grafana_smtp_from_secret():
    docs = _kps_docs()
    files = _grafana_files(docs)
    ini = files["grafana.ini"]
    assert "[smtp]" in ini and "enabled = true" in ini.split("[smtp]")[1].split("[")[0]
    assert "password" not in ini.split("[smtp]")[1].split("[")[0]
    dep = _one(docs, "Deployment", "alpha-monitoring-grafana")["spec"]["template"]["spec"]
    (g,) = [c for c in dep["containers"] if c["name"] == "grafana"]
    assert {"secretRef": {"name": "grafana-smtp"}} in [{k: {"name": v["name"]}} for e in g.get("envFrom", [])
                                                        for k, v in e.items()]


def test_grafana_backup_alert_forward():
    files = _grafana_files(_kps_docs())
    cps = yaml.safe_load(files["contactpoints.yaml"])["contactPoints"]
    (cp,) = [c for c in cps if c["name"] == "backup-email"]
    (recv,) = cp["receivers"]
    assert recv["type"] == "email" and recv["settings"]["addresses"] == "$__env{ALERT_EMAIL_TO}"
    pol = yaml.safe_load(files["policies.yaml"])["policies"][0]
    assert pol["receiver"] == "backup-email"
    (rule,) = [r for g in yaml.safe_load(files["rules.yaml"])["groups"] for r in g["rules"]
               if r["uid"] == "backup-alerts-forward"]
    (q,) = [d for d in rule["data"] if d.get("datasourceUid") == "prometheus"]
    expr = q["model"]["expr"]
    assert 'alertstate="firing"' in expr
    assert "|".join(BACKUP_ALERTS) in expr
    rule2 = _one(_render("backup", "alpha-backup", "backup"), "PrometheusRule", "backup-alerts")
    assert {r["alert"] for g in rule2["spec"]["groups"] for r in g["rules"]} == set(BACKUP_ALERTS)


def test_grafana_datasource_uid():
    ds = yaml.safe_load(_grafana_files(_kps_docs())["datasources.yaml"])["datasources"][0]
    assert ds["uid"] == "prometheus"


def test_grafana_smtp_external_secret():
    (es,) = [d for d in _docs(INFRA / "external-secrets/monitoring.yaml")
             if d["kind"] == "ExternalSecret" and d["metadata"]["name"] == "grafana-smtp"]
    assert es["metadata"]["namespace"] == "monitoring"
    assert es["spec"]["dataFrom"][0]["extract"]["key"] == "monitoring/grafana-smtp"
    out = _make_n_args("apply-external-secrets-monitoring")
    assert "externalsecret grafana-smtp" in out


def test_grafana_smtp_secret_target():
    out = _make_n_args("grafana-smtp-secret")
    assert "kv-put.sh monitoring/grafana-smtp" in out
    for k in ("GF_SMTP_HOST", "GF_SMTP_USER", "GF_SMTP_PASSWORD", "GF_SMTP_FROM_ADDRESS", "ALERT_EMAIL_TO"):
        assert k in out


DRILL = INFRA / "backup/drill.sh"
MODIFIERS = INFRA / "backup/drill-modifiers.yaml"


def test_drill_target():
    out = _make_n_args("backup-drill", "PART=etcd")
    assert "backup/drill.sh etcd" in out
    assert "backup/drill.sh all" in _make_n_args("backup-drill")


def test_drill_script_safe():
    text = DRILL.read_text()
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert "set -euo pipefail" in code
    assert "trap cleanup EXIT" in code and "delete namespace" in code and "backup-drill" in code
    import re
    for verb in ("apply", "create", "delete", "patch", "scale", "rollout"):
        for m in re.finditer(rf"kubectl[^\n|;]*\b{verb}\b[^\n|;]*", code):
            line = m.group(0)
            assert not re.search(r"-n\s+(platform|vault|data)\b", line), line
    assert "127.0.0.1:2379 " not in code and "127.0.0.1:2379\"" not in code
    assert "23790" in code
    restores = re.findall(r"restore create[^\n]*(?:\\\n[^\n]*)*", code)
    assert restores
    for r in restores:
        assert "--namespace-mappings" in r and "backup-drill" in r and "--resource-modifier-configmap" in r


def test_drill_modifiers_detach_from_live_storage():
    (cm,) = _docs(MODIFIERS)
    assert cm["metadata"]["namespace"] == "velero"
    rules = yaml.safe_load(next(iter(cm["data"].values())))["resourceModifierRules"]
    rules = [r for r in rules if r["conditions"]["groupResource"] == "pods"]
    assert {r["conditions"]["resourceNameRegex"] for r in rules} == {"^postgres-0$", "^vault-0$", "^alpha-data-minio-.*$"}
    for r in rules:
        (mp,) = r["mergePatches"]
        patch = json.loads(mp["patchData"])
        assert patch["metadata"]["ownerReferences"] is None
        spec = patch["spec"]
        assert spec["nodeSelector"] == {"alpha.sunstack.org/site": "lan"}
        assert spec["serviceAccountName"] == "default"
        for v in spec["volumes"]:
            assert set(v) == {"name", "emptyDir"}, v
        for c in spec["containers"]:
            assert c["image"].startswith(REGISTRY), c


@pytest.mark.parametrize("pvbs,pinged,rc", [
    (_pvbs(3), True, 0),
    (_pvbs(2), False, 1),
    (_pvbs(2) + _pvbs(1, phase="Failed"), False, 1),
])
def test_velero_heartbeat_requires_all_volumes(tmp_path, pvbs, pinged, rc):
    items = [_backup("Completed", "2026-10-14T19:05:00Z", "2026-10-14T19:00:00Z", name="velero-daily-x")]
    test_velero_heartbeat_script(tmp_path, items, pinged, rc, pvbs=pvbs)


def test_velero_heartbeat_rbac_reads_podvolumebackups():
    role = _one(_heartbeat_docs(), "Role", "velero-heartbeat")
    assert {"apiGroups": ["velero.io"], "resources": ["podvolumebackups"], "verbs": ["get", "list"]} in role["rules"]
    cj = _one(_heartbeat_docs(), "CronJob", "velero-heartbeat")
    env = {e["name"]: e for e in cj["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["EXPECTED_VOLUMES"]["value"] == "6"


def test_vault_ondelete_documented_in_task8():
    assert _one(_vault_pod_sts := _render("vault", "vault", "vault", "values-override.yaml"),
                "StatefulSet", "vault")["spec"]["updateStrategy"]["type"] == "OnDelete"


def test_drill_waits_restored_pod_by_label():
    code = DRILL.read_text()
    body = code[code.index("drill_minio()"):code.index("case \"$PART\"")]
    assert 'wait --for=condition=Ready pod -l "$sel"' in code
    assert '-n "$NS" get pod -l app=minio' in body


def test_vault_backup_token_never_empty():
    out = _make_n_args("vault-backup-token")
    assert '[ -n "$t" ]' in out
    assert "printf %s \"$t\" | vault kv put secret/backup/vault-snapshot-token token=-" in out


def test_drill_execs_velero_server_pod_not_node_agent():
    code = "\n".join(l for l in DRILL.read_text().splitlines() if not l.lstrip().startswith("#"))
    assert "exec deploy/velero" not in code
    assert "get pod -l name=velero" in code


def test_drill_restore_includes_pvc_type_but_pvcs_never_bind():
    code = "\n".join(l for l in DRILL.read_text().splitlines() if not l.lstrip().startswith("#"))
    assert "--include-resources pods,persistentvolumeclaims" in code
    (cm,) = _docs(MODIFIERS)
    rules = yaml.safe_load(next(iter(cm["data"].values())))["resourceModifierRules"]
    (pvc,) = [r for r in rules if r["conditions"]["groupResource"] == "persistentvolumeclaims"]
    assert pvc["conditions"].get("namespaces") in (None, ["backup-drill"])
    (mp,) = pvc["mergePatches"]
    spec = json.loads(mp["patchData"])["spec"]
    assert spec["volumeName"] is None and spec["storageClassName"] == "backup-drill-none"


def test_drill_restore_lists_pv_type_but_never_restores_cluster_resources():
    code = "\n".join(l for l in DRILL.read_text().splitlines() if not l.lstrip().startswith("#"))
    assert "--include-resources pods,persistentvolumeclaims,persistentvolumes" in code
    assert "--include-cluster-resources=false" in code


def test_drill_gates_on_pod_volume_restores_not_restore_phase():
    code = "\n".join(l for l in DRILL.read_text().splitlines() if not l.lstrip().startswith("#"))
    assert "podvolumerestores.velero.io" in code and "velero.io/restore-name=" in code
    assert "fail to patch dynamic PV" in code
    assert "PartiallyFailed" in code


import importlib.util

_spec = importlib.util.spec_from_file_location("minio_compare", INFRA / "backup/minio_compare.py")


def _mc():
    m = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(m)
    return m


START = 1000
RESTORED = ["10 regular file /export/b/o1/part.1", "20 regular file /export/b/o2/part.1",
            "4096 directory /export/b/empty", "5 regular file /export/.minio.sys/tmp/.trash/x",
            "0 regular file /export/.velero/uid"]
LIVE = ["10\t900\t/export/b/o1/part.1", "12288\t900\t/export/b/o1", "20\t900\t/export/b/o2/part.1",
        "4096\t900\t/export/b/empty", "7\t1500\t/export/.minio.sys/tmp/.trash/y", "99999\t900\t/export/b", "1\t900\t/export"]


def test_minio_compare_identical_passes():
    ok, msg = _mc().compare(RESTORED, LIVE, START)
    assert ok, msg
    assert "2 file khớp" in msg


@pytest.mark.parametrize("live_extra,ok", [
    (["5\t1200\t/export/b/new/part.1"], True),
    (["5\t800\t/export/b/old/part.1"], False),
])
def test_minio_compare_live_only(live_extra, ok):
    assert _mc().compare(RESTORED, LIVE + live_extra, START)[0] is ok


def test_minio_compare_deleted_after_backup_passes():
    live = [l for l in LIVE if not l.endswith("/export/b/o2/part.1")]
    ok, msg = _mc().compare(RESTORED, live, START)
    assert ok and "1 xoá sau backup" in msg


@pytest.mark.parametrize("mtime,ok", [(900, False), (1200, True)])
def test_minio_compare_size_mismatch(mtime, ok):
    live = [l for l in LIVE if not l.endswith("/export/b/o1/part.1")] + [f"11\t{mtime}\t/export/b/o1/part.1"]
    assert _mc().compare(RESTORED, live, START)[0] is ok


def test_drill_minio_uses_compare_module():
    code = "\n".join(l for l in DRILL.read_text().splitlines() if not l.lstrip().startswith("#"))
    assert "minio_compare.py" in code and "startTimestamp" in code
    assert "du -ab --time --time-style=+%s /export" in code
    assert "stat -c '%s %F %n'" in code


def test_drill_etcd_fails_fast_when_pod_fails():
    code = "\n".join(l for l in DRILL.read_text().splitlines() if not l.lstrip().startswith("#"))
    body = code[code.index("drill_etcd()"):code.index("velero_restore()")]
    assert "wait --for=jsonpath='{.status.phase}'=Succeeded" not in body
    assert "Succeeded|Failed" in body


def test_grafana_forward_keeps_prometheus_alertname():
    files = _grafana_files(_kps_docs())
    (rule,) = [r for g in yaml.safe_load(files["rules.yaml"])["groups"] for r in g["rules"]
               if r["uid"] == "backup-alerts-forward"]
    (q,) = [d for d in rule["data"] if d.get("datasourceUid") == "prometheus"]
    expr = q["model"]["expr"]
    assert 'label_replace(' in expr and '"backup_alert"' in expr and '"alertname"' in expr
    assert "$labels.backup_alert" in rule["annotations"]["summary"]


def test_prometheus_pod_backup_annotation():
    v = yaml.safe_load((K8S_DIR / "charts/kube-prometheus-stack/values-override.yaml").read_text())
    ann = v["prometheus"]["prometheusSpec"]["podMetadata"]["annotations"]
    assert ann["backup.velero.io/backup-volumes"] == "prometheus-alpha-monitoring-kube-prom-prometheus-db"


def test_airflow_logs_backup_anchor():
    (dep,) = [d for d in _docs(INFRA / "airflow/logs-backup-anchor.yaml") if d["kind"] == "Deployment"]
    assert dep["metadata"]["namespace"] == "airflow"
    pod = dep["spec"]["template"]
    assert pod["metadata"]["annotations"]["backup.velero.io/backup-volumes"] == "logs"
    assert pod["spec"]["nodeSelector"] == {"alpha.sunstack.org/site": "lan"}
    (vol,) = [v for v in pod["spec"]["volumes"] if v["name"] == "logs"]
    assert vol["persistentVolumeClaim"] == {"claimName": "airflow-logs", "readOnly": True}
    assert all(m.get("readOnly") for c in pod["spec"]["containers"] for m in c["volumeMounts"] if m["name"] == "logs")
    assert "infra/airflow/logs-backup-anchor.yaml" in _make_n_args("deploy-airflow")


PKI_FILES = {"ca.crt", "ca.key", "sa.key", "sa.pub", "front-proxy-ca.crt", "front-proxy-ca.key",
             "etcd/ca.crt", "etcd/ca.key"}


def _fake_bin(tmp_path, name, body):
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    p = d / name
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(0o755)


def _fakes(tmp_path, fail_on=""):
    log = tmp_path / "calls.log"
    guard = f'case "$*" in *"{fail_on}"*) exit 1 ;; esac\n' if fail_on else ""
    _fake_bin(tmp_path, "aws", f'{guard}echo "aws $*" >> "{log}"')
    _fake_bin(tmp_path, "curl", f'echo "curl $*" >> "{log}"')
    return log


def _etcd_upload_script():
    (main,) = _etcd_cronjob()["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"]
    return main["command"][-1]


def _run_sh(script_args, tmp_path, env):
    return subprocess.run(script_args, capture_output=True, text=True,
                          env={"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", **env})


def test_etcd_job_uploads_only_pki_needed_to_rebuild(tmp_path):
    log = _fakes(tmp_path)
    res = _run_sh(["sh", "-c", _etcd_upload_script()], tmp_path, {"S3_BUCKET": "b", "ETCD_PING_URL": "http://ping"})
    assert res.returncode == 0, res.stderr
    lines = log.read_text().splitlines()
    pki = [l for l in lines if "/etcd/pki/" in l]
    assert {l.split("/etcd/pki/")[1].split(" ")[0].split("/", 1)[1] for l in pki} == PKI_FILES
    assert all("--checksum-algorithm SHA256" in l for l in lines if l.startswith("aws"))
    assert lines[-1].startswith("curl")


@pytest.mark.parametrize("bad", ["sa.key", "etcd/etcd-"])
def test_etcd_job_no_ping_if_any_upload_fails(tmp_path, bad):
    log = _fakes(tmp_path, fail_on=bad)
    res = _run_sh(["sh", "-c", _etcd_upload_script()], tmp_path, {"S3_BUCKET": "b", "ETCD_PING_URL": "http://ping"})
    assert res.returncode != 0
    assert "curl" not in (log.read_text() if log.exists() else "")


def test_etcd_job_mounts_pki_read_only_in_upload_container_only():
    pod = _etcd_cronjob()["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    (vol,) = [v for v in pod["volumes"] if v.get("hostPath", {}).get("path") == "/etc/kubernetes/pki"]
    (main,) = pod["containers"]
    (mount,) = [m for m in main["volumeMounts"] if m["name"] == vol["name"]]
    assert mount["mountPath"] == "/pki" and mount["readOnly"] is True
    for c in pod["initContainers"]:
        assert vol["name"] not in [m["name"] for m in c.get("volumeMounts", [])], c["name"]


def test_drill_etcd_ignores_pki_objects():
    text = DRILL.read_text()
    assert "--prefix etcd/etcd-" in text
    assert "--prefix etcd/ " not in text


GITLAB_SCRIPT = INFRA / "backup/gitlab-backup-s3.sh"


def _gitlab_env(tmp_path, backup_body='touch "$BACKUP_DIR/9999_new_gitlab_backup.tar"'):
    backups, etc = tmp_path / "backups", tmp_path / "etc"
    backups.mkdir()
    etc.mkdir()
    (etc / "gitlab.rb").write_text("rb")
    (etc / "gitlab-secrets.json").write_text("{}")
    for i, name in enumerate(("1_a_gitlab_backup.tar", "2_b_gitlab_backup.tar", "3_c_gitlab_backup.tar")):
        old = backups / name
        old.write_text("x")
        subprocess.run(["touch", "-d", f"2026-01-0{i + 1}", str(old)], check=True)
    _fake_bin(tmp_path, "gitlab-backup", backup_body)
    envfile = tmp_path / "env"
    envfile.write_text("S3_BUCKET=b\nAWS_DEFAULT_REGION=r\nPING_URL=http://ping\n")
    return {"GITLAB_BACKUP_ENV": str(envfile), "BACKUP_DIR": str(backups), "GITLAB_ETC": str(etc)}, backups


def _run_gitlab(tmp_path, env):
    return _run_sh(["bash", str(GITLAB_SCRIPT)], tmp_path, env)


def test_gitlab_backup_uploads_tar_and_secrets_then_pings(tmp_path):
    log = _fakes(tmp_path)
    env, _ = _gitlab_env(tmp_path)
    res = _run_gitlab(tmp_path, env)
    assert res.returncode == 0, res.stderr
    lines = log.read_text().splitlines()
    uploads = [l for l in lines if l.startswith("aws")]
    names = {l.split("s3://b/gitlab/")[1].split(" ")[0].split("/", 1)[1] for l in uploads}
    assert names == {"9999_new_gitlab_backup.tar", "gitlab.rb", "gitlab-secrets.json"}
    assert all("--checksum-algorithm SHA256" in l for l in uploads)
    assert lines[-1].startswith("curl") and "http://ping" in lines[-1]


def test_gitlab_backup_keeps_two_newest_local_after_success(tmp_path):
    _fakes(tmp_path)
    env, backups = _gitlab_env(tmp_path)
    assert _run_gitlab(tmp_path, env).returncode == 0
    assert {p.name for p in backups.iterdir()} == {"9999_new_gitlab_backup.tar", "3_c_gitlab_backup.tar"}


def test_gitlab_backup_failure_uploads_nothing(tmp_path):
    log = _fakes(tmp_path)
    env, backups = _gitlab_env(tmp_path, backup_body="exit 1")
    assert _run_gitlab(tmp_path, env).returncode != 0
    assert not log.exists()
    assert len(list(backups.iterdir())) == 3


def test_gitlab_backup_rejects_stale_tar_when_no_new_file(tmp_path):
    log = _fakes(tmp_path)
    env, _ = _gitlab_env(tmp_path, backup_body="exit 0")
    assert _run_gitlab(tmp_path, env).returncode != 0
    assert not log.exists()


@pytest.mark.parametrize("bad", ["_gitlab_backup.tar", "gitlab-secrets.json"])
def test_gitlab_backup_upload_failure_no_ping_no_prune(tmp_path, bad):
    log = _fakes(tmp_path, fail_on=bad)
    env, backups = _gitlab_env(tmp_path)
    assert _run_gitlab(tmp_path, env).returncode != 0
    assert "curl" not in (log.read_text() if log.exists() else "")
    assert len(list(backups.iterdir())) == 4


def test_gitlab_backup_cron_runs_daily_after_velero():
    text = (INFRA / "backup/gitlab-backup-s3.cron").read_text()
    assert "PATH=" in text and "/usr/local/bin" in text
    assert "30 20 * * * root /usr/local/sbin/gitlab-backup-s3.sh" in text


RESTORE = INFRA / "backup/restore-control-plane.sh"


def _restore_env(tmp_path, ping_rc=1, namespaces=28, root_ca="CA"):
    log = tmp_path / "calls.log"
    _fake_bin(tmp_path, "ping", f"exit {ping_rc}")
    _fake_bin(tmp_path, "ctr", f'echo "ctr $*" >> "{log}"\nmkdir -p "$RESTORE_WORK/etcd/member"')
    ns_out = "\\n".join(f"namespace/n{i}" for i in range(namespaces))
    _fake_bin(tmp_path, "kubeadm", f'echo "kubeadm $*" >> "{log}"\ncp "$(echo "$*" | sed -E "s/.*--config[= ]([^ ]+).*/\\1/")" "{tmp_path}/kubeadm.yaml"')
    _fake_bin(tmp_path, "kubectl", f'''echo "kubectl $*" >> "{log}"
case "$*" in
  *"get namespaces"*) printf '{ns_out}\\n' ;;
  *kube-root-ca.crt*) printf '%s' '{root_ca}' ;;
  *vault-unseal-key*) echo secret/vault-unseal-key ;;
esac''')
    pki = tmp_path / "pki"
    (pki / "etcd").mkdir(parents=True)
    for f in PKI_FILES:
        (pki / f).write_text("CA" if f == "ca.crt" else "x")
    snap = tmp_path / "etcd.db"
    snap.write_text("snap")
    env = {"ETCD_DATA_DIR": str(tmp_path / "var-lib-etcd"), "PKI_DEST": str(tmp_path / "dest-pki"),
           "RESTORE_WORK": str(tmp_path / "work"), "KUBECONFIG": "/dev/null"}
    args = ["bash", str(RESTORE), "--snapshot", str(snap), "--pki", str(pki), "--endpoint", "10.99.0.6"]
    return args, env, log


DRILL_ARGS = ["--drill", "--expect-namespaces", "28"]


def test_restore_drill_refuses_when_real_network_reachable(tmp_path):
    args, env, log = _restore_env(tmp_path, ping_rc=0)
    res = _run_sh(args + DRILL_ARGS, tmp_path, env)
    assert res.returncode != 0 and "mạng thật" in res.stderr
    assert not log.exists()


def test_restore_refuses_incomplete_pki(tmp_path):
    args, env, log = _restore_env(tmp_path)
    (tmp_path / "pki/sa.key").unlink()
    res = _run_sh(args + DRILL_ARGS, tmp_path, env)
    assert res.returncode != 0 and "sa.key" in res.stderr
    assert not log.exists()


def test_restore_never_overwrites_existing_etcd_data(tmp_path):
    args, env, log = _restore_env(tmp_path)
    existing = tmp_path / "var-lib-etcd" / "member"
    existing.mkdir(parents=True)
    res = _run_sh(args + DRILL_ARGS, tmp_path, env)
    assert res.returncode != 0 and existing.exists()
    assert not log.exists()


def test_restore_restores_etcd_before_kubeadm_with_same_cluster_settings(tmp_path):
    args, env, log = _restore_env(tmp_path)
    res = _run_sh(args + DRILL_ARGS, tmp_path, env)
    assert res.returncode == 0, res.stderr
    lines = log.read_text().splitlines()
    ctr = next(i for i, l in enumerate(lines) if l.startswith("ctr") and "snapshot restore" in l)
    init = next(i for i, l in enumerate(lines) if l.startswith("kubeadm") and " init " in f" {l} ")
    assert ctr < init
    assert "DirAvailable--var-lib-etcd" in lines[init]
    assert "addon/coredns" in lines[init] and "addon/kube-proxy" in lines[init]
    assert (tmp_path / "var-lib-etcd/member").is_dir()
    assert {p.relative_to(tmp_path / "dest-pki").as_posix() for p in (tmp_path / "dest-pki").rglob("*") if p.is_file()} == PKI_FILES
    cfg = (tmp_path / "kubeadm.yaml").read_text()
    for want in ("v1.30.14", "10.96.0.0/12", 'controlPlaneEndpoint: "10.99.0.6:6443"', "realms/internal"):
        assert want in cfg, want


def test_restore_drill_reports_pass_when_state_matches(tmp_path):
    args, env, _ = _restore_env(tmp_path)
    res = _run_sh(args + DRILL_ARGS, tmp_path, env)
    assert res.returncode == 0, res.stderr
    assert "DRILL control-plane: PASS" in res.stdout


@pytest.mark.parametrize("kw", [{"namespaces": 27}, {"root_ca": "OTHER"}])
def test_restore_drill_fails_when_state_differs(tmp_path, kw):
    args, env, _ = _restore_env(tmp_path, **kw)
    res = _run_sh(args + DRILL_ARGS, tmp_path, env)
    assert res.returncode != 0
    assert "DRILL control-plane: FAIL" in res.stdout
