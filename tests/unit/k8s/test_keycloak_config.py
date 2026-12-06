import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def _need_make():
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")


def _make_n(target: str, *args: str) -> str:
    _need_make()
    cmd = ["make", "-n", "-C", str(K8S_DIR), target, *args]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def _make_print_var(name: str) -> str:
    _need_make()
    cmd = ["make", "-s", "-C", str(K8S_DIR), "--eval", "print-%: ; @echo $($*)", f"print-{name}"]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout.strip()


def _mock_kubectl(tmp_path: Path) -> Path:
    argv_log = tmp_path / "kubectl_argv.log"
    stdin_log = tmp_path / "kubectl_stdin.log"
    p = tmp_path / "mock_kubectl.py"
    p.write_text(
        f"""#!/usr/bin/env python3
import base64, os, sys, tarfile
args = sys.argv[1:]
text = " ".join(args)
with open({str(argv_log)!r}, "a") as f:
    f.write(text + "\\n")
    for a in args:
        if a.startswith("--from-file="):
            key, path = a[len("--from-file="):].split("=", 1)
            f.write("FILE %s %d\\n" % (key, os.path.getsize(path)))
            if key.endswith(".tar"):
                with open(path, "rb") as raw:
                    f.write("GZIP %s %d\\n" % (key, raw.read(2) == b"\\x1f\\x8b"))
                with tarfile.open(path) as t:
                    f.write("TAR %s %s\\n" % (key, " ".join(t.getnames())))
if not sys.stdin.isatty():
    data = sys.stdin.read()
    if data:
        with open({str(stdin_log)!r}, "a") as f:
            f.write(data)
if args[:2] == ["get", "secret"] and "keycloak-smtp" in args:
    if os.environ.get("MOCK_GET_FAIL"):
        sys.exit(1)
    for key in ("SMTP_USER", "SMTP_PASSWORD"):
        if "{{.data.%s}}" % key in text:
            sys.stdout.write(base64.b64encode(os.environ.get("MOCK_" + key, "").encode()).decode())
    sys.exit(0)
if args and args[0] == "create":
    sys.stdout.write("apiVersion: v1\\nkind: ConfigMap\\nmetadata:\\n  name: x\\n")
sys.exit(0)
"""
    )
    p.chmod(0o755)
    return p


def _mock_helm(tmp_path: Path) -> Path:
    log = tmp_path / "helm_argv.log"
    p = tmp_path / "mock_helm.sh"
    p.write_text(f'#!/bin/sh\necho "$*" >> {log}\nexit 0\n')
    p.chmod(0o755)
    return p


def _run_make(tmp_path: Path, target: str, *args: str, env: dict = None, path_prefix: str = ""):
    _need_make()
    full_env = {"PATH": path_prefix + SAFE_PATH, "HOME": str(tmp_path), **(env or {})}
    cmd = [
        "make", "-C", str(K8S_DIR), target,
        f"KUBECTL={_mock_kubectl(tmp_path)}",
        f"HELM={_mock_helm(tmp_path)}",
        *args,
    ]
    return subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, env=full_env)


def _kubectl_log(tmp_path: Path) -> str:
    f = tmp_path / "kubectl_argv.log"
    return f.read_text() if f.exists() else ""


def _helm_log(tmp_path: Path) -> str:
    f = tmp_path / "helm_argv.log"
    return f.read_text() if f.exists() else ""


def _env_file(tmp_path: Path, **kv) -> Path:
    p = tmp_path / "test.env"
    p.write_text("".join(f"{k}={v}\n" for k, v in kv.items()))
    return p


def _init_file(tmp_path: Path) -> Path:
    p = tmp_path / "init.json"
    p.write_text('{"root_token": "dummy-root-token"}')
    return p


def test_smtp_overlay_shape():
    d = json.loads((K8S_DIR / "infra/keycloak/smtp-overlay.json").read_text())
    assert d["realm"] == "data-platform"
    assert set(d["smtpServer"]) == {"host", "port", "from", "auth", "starttls", "user", "password"}
    assert d["smtpServer"]["password"] == "$(env:SMTP_PASSWORD)"
    assert d["smtpServer"]["auth"] == "true" and d["smtpServer"]["starttls"] == "true"


def test_smtp_overlay_reads_every_value_from_env():
    d = json.loads((K8S_DIR / "infra/keycloak/smtp-overlay.json").read_text())["smtpServer"]
    for field, var in (("host", "SMTP_HOST"), ("port", "SMTP_PORT"), ("from", "SMTP_FROM"),
                       ("user", "SMTP_USER"), ("password", "SMTP_PASSWORD")):
        assert d[field] == f"$(env:{var})"


def test_realm_json_sets_brain_theme():
    r = json.loads((REPO_ROOT / "infra/keycloak/realm-data-platform.json").read_text())
    assert r["realm"] == "data-platform" and r["loginTheme"] == "brain"


def test_auth_externalsecret():
    docs = [d for d in yaml.safe_load_all((K8S_DIR / "infra/external-secrets/auth.yaml").read_text()) if d]
    (d,) = [d for d in docs if d["metadata"]["name"] == "keycloak-smtp"]
    assert (d["metadata"]["namespace"], d["metadata"]["name"]) == ("auth", "keycloak-smtp")
    s = d["spec"]
    assert s["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
    assert s["refreshInterval"] == "1h"
    assert s["target"] == {"name": "keycloak-smtp", "creationPolicy": "Owner"}
    assert s["dataFrom"][0]["extract"]["key"] == "auth/keycloak-smtp"


def test_keycloak_smtp_secret_targets_vault(tmp_path):
    env_file = _env_file(tmp_path, SMTP_USER="u@x", SMTP_PASSWORD="p")
    out = _make_n("keycloak-smtp-secret", f"ENV_FILE={env_file}", "VAULT_INIT_FILE=/x.json")
    assert "kv-put.sh auth/keycloak-smtp" in out and "create secret" not in out


def test_keycloak_smtp_secret_payload(tmp_path):
    env_file = _env_file(tmp_path, SMTP_HOST="", SMTP_PORT="", SMTP_USER="u@x",
                         SMTP_PASSWORD="dummy-pw-123", SMTP_FROM="")
    res = _run_make(tmp_path, "keycloak-smtp-secret", f"ENV_FILE={env_file}",
                    f"VAULT_INIT_FILE={_init_file(tmp_path)}")
    assert res.returncode == 0, res.stderr
    stdin_lines = (tmp_path / "kubectl_stdin.log").read_text().splitlines()
    assert stdin_lines[0] == "dummy-root-token"
    payload = json.loads("\n".join(stdin_lines[1:]))
    assert payload == {"SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": "587", "SMTP_FROM": "u@x",
                       "SMTP_USER": "u@x", "SMTP_PASSWORD": "dummy-pw-123"}
    argv = _kubectl_log(tmp_path)
    assert "dummy-pw-123" not in argv and "dummy-root-token" not in argv
    assert "auth/keycloak-smtp" in argv


def test_keycloak_smtp_secret_keeps_explicit_values(tmp_path):
    env_file = _env_file(tmp_path, SMTP_HOST="mail.example", SMTP_PORT="2525", SMTP_USER="u",
                         SMTP_PASSWORD="p", SMTP_FROM="noreply@example")
    res = _run_make(tmp_path, "keycloak-smtp-secret", f"ENV_FILE={env_file}",
                    f"VAULT_INIT_FILE={_init_file(tmp_path)}")
    assert res.returncode == 0, res.stderr
    payload = json.loads("\n".join((tmp_path / "kubectl_stdin.log").read_text().splitlines()[1:]))
    assert payload["SMTP_HOST"] == "mail.example" and payload["SMTP_PORT"] == "2525"
    assert payload["SMTP_FROM"] == "noreply@example"


def test_keycloak_smtp_secret_missing_env_file():
    _need_make()
    res = subprocess.run(
        ["make", "-C", str(K8S_DIR), "keycloak-smtp-secret", "ENV_FILE=/nonexistent", "KUBECTL=true"],
        cwd=REPO_ROOT, capture_output=True, text=True,
    )
    assert res.returncode != 0 and "/nonexistent" in res.stderr


def _create_lines(log: str, name: str) -> list[str]:
    return [ln for ln in log.splitlines() if ln.startswith(f"create configmap {name}")]


SMTP_SET = {"MOCK_SMTP_USER": "u", "MOCK_SMTP_PASSWORD": "p"}


def test_keycloak_config_includes_smtp_overlay_when_set(tmp_path):
    res = _run_make(tmp_path, "keycloak-config", env=SMTP_SET)
    assert res.returncode == 0, res.stderr
    (create,) = _create_lines(_kubectl_log(tmp_path), "keycloak-realm-config")
    assert "data-platform.json=" in create and "zz-smtp.json=" in create
    assert "-n auth" in create and "--dry-run=client -o yaml" in create
    assert "bỏ qua SMTP" not in res.stdout + res.stderr


@pytest.mark.parametrize("user,password", [("", ""), ("u", ""), ("", "p")])
def test_keycloak_config_skips_smtp_overlay_when_empty(tmp_path, user, password):
    res = _run_make(tmp_path, "keycloak-config",
                    env={"MOCK_SMTP_USER": user, "MOCK_SMTP_PASSWORD": password})
    assert res.returncode == 0, res.stderr
    log = _kubectl_log(tmp_path)
    assert "zz-smtp.json" not in log
    assert "bỏ qua SMTP" in res.stdout + res.stderr
    assert "data-platform.json=" in log
    assert "keycloak-theme-brain" in log


def test_keycloak_config_waits_for_externalsecret_first(tmp_path):
    res = _run_make(tmp_path, "keycloak-config", env=SMTP_SET)
    assert res.returncode == 0, res.stderr
    log = _kubectl_log(tmp_path)
    assert "wait --for=condition=Ready externalsecret keycloak-smtp -n auth --timeout=120s" in log
    assert log.index("external-secrets/auth.yaml") < log.index("get secret keycloak-smtp") \
        < log.index("create configmap keycloak-realm-config")


def test_keycloak_config_theme_is_uncompressed_tar_of_brain(tmp_path):
    res = _run_make(tmp_path, "keycloak-config", env=SMTP_SET)
    assert res.returncode == 0, res.stderr
    log = _kubectl_log(tmp_path)
    (create,) = _create_lines(log, "keycloak-theme-brain")
    tmp_ref = re.search(r"--from-file=brain\.tar=(\S+)", create)
    assert tmp_ref, create
    members = next(ln for ln in log.splitlines() if ln.startswith("TAR brain.tar ")).split()[2:]
    assert "brain/login/login.ftl" in members
    assert "\nGZIP brain.tar 0\n" in log
    assert not Path(tmp_ref.group(1)).exists(), "file tar tạm phải bị xoá sau lệnh"


def test_keycloak_config_applies_both_configmaps(tmp_path):
    res = _run_make(tmp_path, "keycloak-config", env=SMTP_SET)
    assert res.returncode == 0, res.stderr
    log = _kubectl_log(tmp_path)
    apply_lines = [ln for ln in log.splitlines() if ln.startswith("apply ") and ln.endswith("-f -")]
    assert len(apply_lines) == 2


def test_keycloak_config_applies_server_side(tmp_path):
    res = _run_make(tmp_path, "keycloak-config", env=SMTP_SET)
    assert res.returncode == 0, res.stderr
    apply_lines = [ln for ln in _kubectl_log(tmp_path).splitlines() if ln.startswith("apply ") and ln.endswith("-f -")]
    assert len(apply_lines) == 2
    for ln in apply_lines:
        assert "--server-side" in ln
        assert "--force-conflicts" in ln
        assert "--field-manager=keycloak-config" in ln


@pytest.mark.parametrize("failing_tool", ["mktemp", "tar"])
def test_keycloak_config_aborts_when_temp_tar_fails(tmp_path, failing_tool):
    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir()
    fake = fake_bin / failing_tool
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    res = _run_make(tmp_path, "keycloak-config", env=SMTP_SET, path_prefix=f"{fake_bin}:")
    assert res.returncode != 0, res.stdout
    assert failing_tool in res.stderr
    assert "create configmap keycloak-theme-brain" not in _kubectl_log(tmp_path)


def test_keycloak_config_aborts_when_secret_unreadable(tmp_path):
    res = _run_make(tmp_path, "keycloak-config", env={"MOCK_GET_FAIL": "1"})
    assert res.returncode != 0
    assert "keycloak-smtp" in res.stderr
    assert "create configmap" not in _kubectl_log(tmp_path)


def test_theme_checksum_stable():
    a, b = (_make_print_var("THEME_BRAIN_SHA") for _ in range(2))
    assert re.fullmatch(r"[0-9a-f]{64}", a) and a == b


def test_deploy_auth_wires_config_and_checksum():
    out = _make_n("deploy-auth")
    assert out.index("create configmap keycloak-realm-config") < out.index("upgrade --install")
    assert "--set-string keycloak.podAnnotations.checksum/theme-brain=" in out


def test_upgrade_auth_wires_config_and_checksum_and_keeps_eso_flag():
    out = _make_n("upgrade-auth")
    assert out.index("create configmap keycloak-realm-config") < out.index("helm upgrade")
    assert "--set-string keycloak.podAnnotations.checksum/theme-brain=" in out
    assert "--set externalSecrets.enabled=false" in out


@pytest.mark.parametrize("target", ["deploy-auth", "upgrade-auth"])
def test_auth_targets_pass_real_checksum_to_helm(tmp_path, target):
    res = _run_make(tmp_path, target, env=SMTP_SET)
    assert res.returncode == 0, res.stderr
    sha = _make_print_var("THEME_BRAIN_SHA")
    assert f"keycloak.podAnnotations.checksum/theme-brain={sha}" in _helm_log(tmp_path)
    assert "create configmap keycloak-realm-config" in _kubectl_log(tmp_path)


def test_apply_external_secrets_untouched_by_auth():
    out = _make_n("apply-external-secrets")
    assert "external-secrets/auth.yaml" not in out
    assert "keycloak-smtp" not in out


def test_apply_external_secrets_auth_target():
    out = _make_n("apply-external-secrets-auth")
    assert "apply -f" in out and "external-secrets/auth.yaml" in out
    assert "wait --for=condition=Ready externalsecret keycloak-smtp -n auth --timeout=120s" in out


def _render_auth(extra_args=None):
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = ["helm", "template", "alpha-auth", "k8s/charts/auth", "-n", "auth", *(extra_args or [])]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _find_doc(docs, kind, name_contains):
    for d in docs:
        if d.get("kind") == kind and name_contains in d.get("metadata", {}).get("name", ""):
            return d
    return None


def test_config_cli_job():
    job = _find_doc(_render_auth(), "Job", "keycloak-config-cli")
    assert job is not None, "Job keycloak-config-cli không render (keycloakConfigCli.enabled?)"
    pod = job["spec"]["template"]["spec"]
    c = pod["containers"][0]
    assert c["image"] == "192.168.145.90:5000/quay.io/adorsys/keycloak-config-cli:6.5.1-26"
    assert c["command"] == ["java"] and c["args"] == ["-jar", "/app/keycloak-config-cli.jar"]
    env = {e["name"]: e.get("value") for e in c["env"]}
    assert env["IMPORT_VARSUBSTITUTION_ENABLED"] == "true"
    assert env["IMPORT_FILES_LOCATIONS"] == "/config/*"
    assert {"secretRef": {"name": "keycloak-smtp"}} in c["envFrom"]
    vol = next(v for v in pod["volumes"] if v["name"] == "config-volume")
    assert vol["configMap"]["name"] == "keycloak-realm-config"


def test_theme_init_container_after_prepare_write_dirs():
    sts = _find_doc(_render_auth(), "StatefulSet", "alpha-auth-keycloak")
    assert sts is not None
    pod = sts["spec"]["template"]["spec"]
    names = [c["name"] for c in pod["initContainers"]]
    assert names.index("prepare-write-dirs") < names.index("install-theme-brain")
    ic = pod["initContainers"][names.index("install-theme-brain")]
    assert ic["image"] == "192.168.145.90:5000/docker.io/bitnamilegacy/keycloak:26.3.3-debian-12-r0"
    assert "tar xf /theme-src/brain.tar -C /themes" in " ".join(ic["command"] + ic.get("args", []))
    mounts = {m["mountPath"]: m for m in ic["volumeMounts"]}
    assert mounts["/themes"]["name"] == "empty-dir" and mounts["/themes"]["subPath"] == "app-themes-dir"
    assert mounts["/theme-src"].get("readOnly") is True
    src = next(v for v in pod["volumes"] if v["name"] == mounts["/theme-src"]["name"])
    assert src["configMap"]["name"] == "keycloak-theme-brain"
    assert ic["securityContext"]["runAsUser"] == 1000 and ic["securityContext"]["runAsNonRoot"] is True


def test_no_confidential_client_secret_hardcoded():
    bad = []
    for name in ("realm-data-platform.json", "realm-internal.json"):
        realm = json.loads((REPO_ROOT / "infra/keycloak" / name).read_text())
        for c in realm.get("clients", []):
            if c.get("publicClient") or c.get("bearerOnly") or "secret" not in c:
                continue
            if not re.fullmatch(r"\$\(env:[A-Z0-9_]+\)", c["secret"]):
                bad.append(f"{name}:{c['clientId']}")
    assert bad == []


def test_config_cli_gets_alpha_web_client_secret():
    realm = json.loads((REPO_ROOT / "infra/keycloak/realm-data-platform.json").read_text())
    (c,) = [c for c in realm["clients"] if c["clientId"] == "alpha-web"]
    assert c["secret"] == "$(env:ALPHA_WEB_CLIENT_SECRET)"
    values = yaml.safe_load((K8S_DIR / "charts/auth/values.yaml").read_text())
    by_name = {e["name"]: e for e in values["keycloak"]["keycloakConfigCli"]["extraEnvVars"]}
    assert by_name["ALPHA_WEB_CLIENT_SECRET"]["valueFrom"]["secretKeyRef"] == {
        "name": "oauth2-proxy-client-secret", "key": "client-secret"}


@pytest.mark.parametrize("name", ["realm-data-platform.json", "realm-internal.json"])
def test_realm_records_auth_and_admin_events(name):
    realm = json.loads((REPO_ROOT / "infra/keycloak" / name).read_text())
    assert realm["eventsEnabled"] is True
    assert realm["adminEventsEnabled"] is True
    assert realm["adminEventsDetailsEnabled"] is False
    assert realm["eventsExpiration"] == 2592000
    assert "jboss-logging" in realm["eventsListeners"]


@pytest.mark.parametrize("name", ["realm-data-platform.json", "realm-internal.json"])
def test_realm_csp_has_default_src_fallback(name):
    realm = json.loads((REPO_ROOT / "infra/keycloak" / name).read_text())
    csp = realm["browserSecurityHeaders"]["contentSecurityPolicy"]
    directives = {d.split()[0]: d.split()[1:] for d in csp.split(";") if d.strip()}
    assert directives["default-src"] == ["'self'"]
    assert directives["frame-ancestors"] == ["'self'"]
    assert directives["object-src"] == ["'none'"]
    assert "form-action" not in directives
    assert not any("*" in s for v in directives.values() for s in v)


def test_user_profile_overlay_matches_compose_source():
    d = json.loads((K8S_DIR / "infra/keycloak/user-profile-overlay.json").read_text())
    assert d["realm"] == "data-platform"
    (comp,) = d["components"]["org.keycloak.userprofile.UserProfileProvider"]
    (cfg,) = comp["config"]["kc.user.profile.config"]
    assert json.loads(cfg) == json.loads((REPO_ROOT / "infra/keycloak/user-profile.json").read_text())
