import json
from pathlib import Path
import shutil
import subprocess
import sys
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"


def _helm_template_raw(
    release: str,
    chart_dir: str,
    ns: str,
    values_file: str = None,
    extra: list[str] = None,
) -> str:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = ["helm", "template", release, str(REPO_ROOT / chart_dir), "-n", ns]
    if values_file:
        cmd.extend(["-f", str(REPO_ROOT / values_file)])
    if extra:
        cmd.extend(extra)
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def _helm_template(
    release: str,
    chart_dir: str,
    ns: str,
    values_file: str = None,
    extra: list[str] = None,
) -> list[dict]:
    raw = _helm_template_raw(release, chart_dir, ns, values_file=values_file, extra=extra)
    return [d for d in yaml.safe_load_all(raw) if d is not None]


def _make_n(target: str, *args: str) -> str:
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    cmd = ["make", "-n", "-C", str(K8S_DIR), target, *args]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


class MockLog:
    def __init__(self, argv_file: Path, stdin_file: Path):
        self._argv_file = argv_file
        self._stdin_file = stdin_file

    @property
    def calls(self) -> list[str]:
        if not self._argv_file.exists():
            return []
        text = self._argv_file.read_text()
        return [line for line in text.splitlines() if line]

    @property
    def argv_text(self) -> str:
        return "\n".join(self.calls)

    @property
    def stdin_text(self) -> str:
        if not self._stdin_file.exists():
            return ""
        return self._stdin_file.read_text()


def _run_script(
    tmp_path: Path, script_name: str, args: list[str], stdin: str = "", init: Path = None
) -> tuple[MockLog, subprocess.CompletedProcess]:
    argv_log = tmp_path / "mock_argv.log"
    stdin_log = tmp_path / "mock_stdin.log"

    mock_kubectl = tmp_path / "mock_kubectl.py"
    mock_kubectl_content = f"""#!/usr/bin/env python3
import sys
from pathlib import Path

argv_log = Path("{argv_log}")
stdin_log = Path("{stdin_log}")

args = sys.argv[1:]
args_str = " ".join(args)

with open(argv_log, "a") as f:
    f.write(args_str + "\\n")

if not sys.stdin.isatty():
    stdin_data = sys.stdin.read()
    if stdin_data:
        with open(stdin_log, "a") as f:
            f.write(stdin_data)

sys.exit(0)
"""
    mock_kubectl.write_text(mock_kubectl_content)
    mock_kubectl.chmod(0o755)

    script_path = K8S_DIR / "infra/vault" / script_name
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "KUBECTL": str(mock_kubectl),
        "NS_VAULT": "vault",
    }
    if init is not None:
        env["VAULT_INIT_FILE"] = str(init)

    res = subprocess.run(
        [str(script_path)] + args,
        cwd=REPO_ROOT,
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
    )
    return MockLog(argv_log, stdin_log), res


def test_eso_override_renders_mirror_images():
    docs = _helm_template(
        "external-secrets",
        "k8s/charts/external-secrets",
        "external-secrets",
        "k8s/charts/external-secrets/values-override.yaml",
    )
    deps = [d for d in docs if d["kind"] == "Deployment"]
    assert {d["metadata"]["name"] for d in deps} == {
        "external-secrets",
        "external-secrets-webhook",
        "external-secrets-cert-controller",
    }
    for d in deps:
        pod = d["spec"]["template"]["spec"]
        assert {"name": "regcred"} in pod["imagePullSecrets"]
        c = pod["containers"][0]
        assert c["image"] == "192.168.145.90:5000/ghcr.io/external-secrets/external-secrets:v2.12.0"
        assert "limits" in c["resources"]
    assert any(d["kind"] == "CustomResourceDefinition" for d in docs)


def test_cluster_secret_store():
    css = yaml.safe_load((K8S_DIR / "infra/external-secrets/cluster-secret-store.yaml").read_text())
    assert css["apiVersion"] == "external-secrets.io/v1" and css["kind"] == "ClusterSecretStore"
    assert css["metadata"]["name"] == "vault"
    v = css["spec"]["provider"]["vault"]
    assert v["server"] == "http://vault.vault.svc.cluster.local:8200"
    assert v["path"] == "secret" and v["version"] == "v2"
    k = v["auth"]["kubernetes"]
    assert k["mountPath"] == "kubernetes" and k["role"] == "eso"
    assert k["serviceAccountRef"] == {"name": "external-secrets", "namespace": "external-secrets"}


def test_policy_read_only():
    hcl = (K8S_DIR / "infra/vault/policy-eso-read.hcl").read_text()
    assert 'path "secret/data/*"' in hcl and 'path "secret/metadata/*"' in hcl
    for w in ("create", "update", "delete", "sudo"):
        assert w not in hcl


def test_kv_put_sends_token_and_data_on_stdin_only(tmp_path):
    init = tmp_path / "init.json"
    init.write_text('{"root_token": "ROOT-TOK-123"}')
    log, res = _run_script(tmp_path, "kv-put.sh", ["airflow/x"], stdin='{"K": "SECRET-VAL"}', init=init)
    assert res.returncode == 0
    assert "ROOT-TOK-123" not in log.argv_text and "SECRET-VAL" not in log.argv_text
    assert log.stdin_text.splitlines()[0] == "ROOT-TOK-123"
    assert json.loads("\n".join(log.stdin_text.splitlines()[1:])) == {"K": "SECRET-VAL"}
    assert "airflow/x" in log.argv_text and "-c" in log.argv_text and "vault-0" in log.argv_text


def test_kv_put_rejects_non_object(tmp_path):
    init = tmp_path / "init.json"
    init.write_text('{"root_token": "t"}')
    log, res = _run_script(tmp_path, "kv-put.sh", ["a/b"], stdin='["x"]', init=init)
    assert res.returncode == 2 and log.calls == []


def test_vault_exec_requires_init_file(tmp_path):
    log, res = _run_script(tmp_path, "vault-exec.sh", ["true"], stdin="", init=tmp_path / "missing.json")
    assert res.returncode == 2 and log.calls == []


def test_vault_configure_steps_in_order():
    out = _make_n("vault-configure", "VAULT_INIT_FILE=/x.json")
    order = [
        "secrets enable -path=secret kv-v2",
        "auth enable kubernetes",
        "auth/kubernetes/config",
        "policy write eso-read",
        "auth/kubernetes/role/eso",
        "cluster-secret-store.yaml",
        "condition=Ready",
    ]
    idx = [out.find(t) for t in order]
    assert -1 not in idx and idx == sorted(idx), dict(zip(order, idx))
    assert "bound_service_account_names=external-secrets" in out
    assert "bound_service_account_namespaces=external-secrets" in out


BATCH1 = {
    ("airflow", "airflow-runtime-env"),
    ("airflow", "airflow-fernet-key"),
    ("airflow", "airflow-api-secret"),
    ("airflow", "airflow-jwt-secret"),
    ("data", "alpha-ui-basic-auth"),
    ("airflow", "alpha-ui-basic-auth"),
}


def _read_list(path: Path) -> list[list[str]]:
    rows = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        rows.append(line.split())
    return rows


def _run_cutover(
    tmp_path: Path,
    list_rows: list,
    before: dict,
    after: dict,
    keep: bool = False,
) -> tuple[MockLog, subprocess.CompletedProcess]:
    argv_log = tmp_path / "mock_argv.log"
    stdin_log = tmp_path / "mock_stdin.log"
    applied_flag = tmp_path / "applied.flag"
    before_json_file = tmp_path / "mock_before.json"
    after_json_file = tmp_path / "mock_after.json"

    before_json_file.write_text(json.dumps(before))
    after_json_file.write_text(json.dumps(after))

    mock_kubectl = tmp_path / "mock_kubectl.py"
    mock_kubectl_content = f"""#!/usr/bin/env python3
import sys
import json
from pathlib import Path

argv_log = Path("{argv_log}")
stdin_log = Path("{stdin_log}")
applied_flag = Path("{applied_flag}")
before_file = Path("{before_json_file}")
after_file = Path("{after_json_file}")

args = sys.argv[1:]
args_str = " ".join(args)

with open(argv_log, "a") as f:
    f.write(args_str + "\\n")

if not sys.stdin.isatty():
    stdin_data = sys.stdin.read()
    if stdin_data:
        with open(stdin_log, "a") as f:
            f.write(stdin_data)

# Check if command is get secret
if "get" in args and "secret" in args:
    secret_name = None
    namespace = None
    for i, a in enumerate(args):
        if a == "secret" and i + 1 < len(args) and not args[i+1].startswith("-"):
            secret_name = args[i+1]
        elif a in ("-n", "--namespace") and i + 1 < len(args):
            namespace = args[i+1]
    
    key = f"{{namespace}}/{{secret_name}}" if namespace and secret_name else None
    data_map = json.loads(after_file.read_text()) if applied_flag.exists() else json.loads(before_file.read_text())
    
    if key and key in data_map:
        val = data_map[key]
        if "-o" in args and "yaml" in args:
            lines = [
                "apiVersion: v1",
                "kind: Secret",
                "metadata:",
                f"  name: {{secret_name}}",
                f"  namespace: {{namespace}}",
                "data:",
            ]
            for k, v in val.items():
                lines.append(f"  {{k}}: {{v}}")
            print("\\n".join(lines))
            sys.exit(0)
        elif "-o" in args and "json" in args:
            doc = {{
                "apiVersion": "v1",
                "kind": "Secret",
                "metadata": {{"name": secret_name, "namespace": namespace}},
                "data": val
            }}
            print(json.dumps(doc))
            sys.exit(0)
    else:
        sys.stderr.write(f"Error from server (NotFound): secrets \\"{{secret_name}}\\" not found\\n")
        sys.exit(1)

sys.exit(0)
"""
    mock_kubectl.write_text(mock_kubectl_content)
    mock_kubectl.chmod(0o755)

    list_file = tmp_path / "test.list"
    lines = []
    for r in list_rows:
        lines.append(" ".join(r))
    list_file.write_text("\n".join(lines) + "\n")

    init_file = tmp_path / "init.json"
    init_file.write_text('{"root_token": "ROOT-TEST-TOKEN"}')

    backup_dir = tmp_path / "backup"
    backup_dir.mkdir(parents=True, exist_ok=True)

    cutover_script = K8S_DIR / "infra/vault/cutover.sh"
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "KUBECTL": str(mock_kubectl),
        "VAULT_INIT_FILE": str(init_file),
        "BACKUP_DIR": str(backup_dir),
        "NS_VAULT": "vault",
    }

    cmd = [str(cutover_script)]
    if keep:
        cmd.append("--keep")
    cmd.extend([
        str(list_file),
        "--",
        sys.executable,
        "-c",
        f"from pathlib import Path; Path('{applied_flag}').touch()",
    ])
    res = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    return MockLog(argv_log, stdin_log), res


def test_batch1_externalsecrets():
    found = {}
    for f in ("airflow.yaml", "data.yaml"):
        for d in yaml.safe_load_all((K8S_DIR / "infra/external-secrets" / f).read_text()):
            if not d:
                continue
            assert d["apiVersion"] == "external-secrets.io/v1" and d["kind"] == "ExternalSecret"
            s = d["spec"]
            assert s["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
            assert s["refreshInterval"] == "1h"
            assert s["target"]["name"] == d["metadata"]["name"]
            assert s["target"]["creationPolicy"] == "Owner"
            found[(d["metadata"]["namespace"], d["metadata"]["name"])] = s["dataFrom"][0]["extract"]["key"]
    assert set(found) == BATCH1
    assert (
        found[("data", "alpha-ui-basic-auth")]
        == found[("airflow", "alpha-ui-basic-auth")]
        == "shared/alpha-ui-basic-auth"
    )
    assert found[("airflow", "airflow-runtime-env")] == "airflow/airflow-runtime-env"


def test_batch1_list_matches_externalsecrets():
    rows = _read_list(K8S_DIR / "infra/vault/batch1.list")
    assert {(r[0], r[1]) for r in rows} == BATCH1


def test_cutover_stops_before_restart_on_mismatch(tmp_path):
    log, res = _run_cutover(
        tmp_path,
        list_rows=[("airflow", "s1", "airflow/s1", "yes", "deployment/d1")],
        before={"airflow/s1": {"k": "QQ=="}},
        after={"airflow/s1": {"k": "Qg=="}},
    )
    assert res.returncode == 1
    assert not any("rollout" in c for c in log.calls)
    assert (tmp_path / "backup" / "airflow-s1.yaml").exists()


def test_cutover_restarts_once_when_all_match(tmp_path):
    rows = [
        ("airflow", "s1", "airflow/s1", "yes", "deployment/d1"),
        ("airflow", "s2", "airflow/s2", "yes", "deployment/d1"),
    ]
    log, res = _run_cutover(
        tmp_path,
        list_rows=rows,
        before={"airflow/s1": {"k": "QQ=="}, "airflow/s2": {"k": "Qg=="}},
        after={"airflow/s1": {"k": "QQ=="}, "airflow/s2": {"k": "Qg=="}},
    )
    assert res.returncode == 0
    assert sum("rollout restart" in c and "deployment/d1" in c for c in log.calls) == 1
    assert "QQ==" not in log.argv_text


def test_cutover_seed_no_row_compares_against_seeding_row(tmp_path):
    rows = [
        ("data", "b", "shared/b", "yes", "-"),
        ("airflow", "b", "shared/b", "no", "-"),
    ]
    log, res = _run_cutover(
        tmp_path,
        list_rows=rows,
        before={"data/b": {"auth": "WA=="}, "airflow/b": {"auth": "WQ=="}},
        after={"data/b": {"auth": "WA=="}, "airflow/b": {"auth": "WA=="}},
    )
    assert res.returncode == 0 and "WARNING" in res.stdout + res.stderr


CHART_SECRETS = {
    "platform": ("platform", {"api-secret", "frontend-secret", "postgres-secret", "worker-secret"}),
    "auth": ("auth", {"oauth2-proxy-client-secret"}),
    "data": ("data", {"hive-metastore-db-secret"}),
}


@pytest.mark.parametrize("chart", CHART_SECRETS)
@pytest.mark.parametrize("enabled", [False, True])
def test_toggle_swaps_secret_for_externalsecret(chart, enabled):
    ns, names = CHART_SECRETS[chart]
    docs = _helm_template(
        f"alpha-{chart}",
        f"k8s/charts/{chart}",
        ns,
        None,
        ["--set", f"externalSecrets.enabled={str(enabled).lower()}", "--set", "worker.keda.enabled=false"],
    )
    secrets = {d["metadata"]["name"] for d in docs if d["kind"] == "Secret"}
    ess = {d["metadata"]["name"]: d for d in docs if d["kind"] == "ExternalSecret"}
    if enabled:
        assert names.isdisjoint(secrets) and set(ess) == names
        for n, d in ess.items():
            assert d["spec"]["dataFrom"][0]["extract"]["key"] == f"{ns}/{n}"
            assert d["spec"]["target"] == {"name": n, "creationPolicy": "Owner"}
            assert d["spec"]["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
    else:
        assert names <= secrets and ess == {}


@pytest.mark.parametrize("chart", CHART_SECRETS)
def test_default_render_unchanged(chart):
    ns, _ = CHART_SECRETS[chart]
    a = _helm_template_raw(f"alpha-{chart}", f"k8s/charts/{chart}", ns)
    b = _helm_template_raw(f"alpha-{chart}", f"k8s/charts/{chart}", ns, extra=["--set", "externalSecrets.enabled=false"])
    
    import re

    def _strip_volatiles(s: str) -> str:
        s = re.sub(r"(\s+checksum/[a-zA-Z0-9_-]+: )[0-9a-f]+", r"\1STATIC_CHECKSUM", s)
        s = re.sub(r'(\s+admin-password: )".*?"', r'\1"STATIC_PWD"', s)
        s = re.sub(r'(\s+db-password: )".*?"', r'\1"STATIC_PWD"', s)
        s = re.sub(r'(\s+rootUser: )".*?"', r'\1"STATIC_USER"', s)
        s = re.sub(r'(\s+rootPassword: )".*?"', r'\1"STATIC_PWD"', s)
        s = re.sub(r'(\s+cookie-secret: )".*?"', r'\1"STATIC_COOKIE"', s)
        return s

    assert _strip_volatiles(a) == _strip_volatiles(b)


@pytest.mark.parametrize("chart", CHART_SECRETS)
def test_batch2_list_matches_chart(chart):
    ns, names = CHART_SECRETS[chart]
    rows = _read_list(K8S_DIR / f"infra/vault/batch2-{chart}.list")
    assert {(r[0], r[1]) for r in rows} == {(ns, n) for n in names}
    assert all(r[2] == f"{ns}/{r[1]}" and r[3] == "yes" for r in rows)


def test_upgrade_targets_pass_toggle():
    for t in ("upgrade-platform", "upgrade-auth", "upgrade-data"):
        assert "--set externalSecrets.enabled=true" in _make_n(t, "EXTERNAL_SECRETS=true")


def test_deploy_targets_pass_toggle():
    for t in ("deploy-platform", "deploy-auth", "deploy-data"):
        assert "--set externalSecrets.enabled=true" in _make_n(t, "EXTERNAL_SECRETS=true")
        assert "--set externalSecrets.enabled=false" in _make_n(t)


def test_cutover_batch2_annotates_keep_before_upgrade():
    out = _make_n("vault-cutover-batch2", "CHART=auth", "VAULT_INIT_FILE=/x.json")
    assert "batch2-auth.list" in out
    assert "--reuse-values" in out
    assert "externalSecrets.enabled=true" in out
    assert "upgrade alpha-auth" in out
    assert "EXTERNAL_SECRETS=true" not in out


def test_cutover_batch2_platform_keeps_image_tags():
    out = _make_n("vault-cutover-batch2", "CHART=platform", "VAULT_INIT_FILE=/x.json")
    assert "--reuse-values" in out
    assert "--namespace platform" in out
    assert "--timeout 30m" in out
    assert "image.tag" not in out


def test_cutover_keep_flag_annotates_keep_before_apply(tmp_path):
    rows = [("auth", "s1", "auth/s1", "yes", "deployment/d1")]
    log, res = _run_cutover(
        tmp_path,
        list_rows=rows,
        before={"auth/s1": {"k": "QQ=="}},
        after={"auth/s1": {"k": "QQ=="}},
        keep=True,
    )
    assert res.returncode == 0
    annotate_call = "annotate secret s1 -n auth helm.sh/resource-policy=keep --overwrite"
    assert annotate_call in log.calls
    applied_flag = tmp_path / "applied.flag"
    assert applied_flag.exists()


