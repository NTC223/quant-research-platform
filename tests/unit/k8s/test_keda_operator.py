import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
KEDA_CHART = K8S_DIR / "charts" / "keda"
REGISTRY = "192.168.145.90:5000/"


def _make_n(target, *extra):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target, *extra],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def _render_keda():
    if shutil.which("helm") is None:
        pytest.skip("helm not installed on host")
    res = subprocess.run(["helm", "template", "keda", str(KEDA_CHART), "-n", "keda",
                          "-f", str(KEDA_CHART / "values-override.yaml")],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _pod_images(docs):
    images = []
    for d in docs:
        pod = d.get("spec", {}).get("template", {}).get("spec", {})
        for c in pod.get("containers", []) + pod.get("initContainers", []):
            images.append(c["image"])
    return images


def test_keda_images_from_local_registry():
    docs = _render_keda()
    images = _pod_images(docs)
    assert len(images) >= 3
    bad = [i for i in images if not i.startswith(REGISTRY)]
    assert not bad, f"image không từ registry nội bộ: {bad}"


def test_keda_operator_pod_label_matches_platform_netpol_peer():
    docs = _render_keda()
    (op,) = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "keda-operator"]
    assert op["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/name"] == "keda-operator"


def test_keda_makefile_targets():
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-p", "-C", str(K8S_DIR)], cwd=REPO_ROOT,
                         capture_output=True, text=True)
    for t in ("mirror-keda-images", "keda-install", "keda-pg-secret", "keda-pg-role"):
        assert re.search(rf"^{re.escape(t)}:", res.stdout, re.M), t
    assert re.search(r"^RELEASE_KEDA \?= keda$", res.stdout, re.M) or "RELEASE_KEDA = keda" in res.stdout
    assert re.search(r"^NS_KEDA \?= keda$", res.stdout, re.M) or "NS_KEDA = keda" in res.stdout


def test_keda_install_target():
    out = _make_n("keda-install")
    assert "upgrade --install keda" in out
    assert str(KEDA_CHART) in out
    assert "-n keda --create-namespace" in out
    assert f"-f {KEDA_CHART}/values-override.yaml" in out
    assert "--wait --timeout 10m" in out


def test_mirror_keda_images_target():
    out = _make_n("mirror-keda-images", "DOCKER_BIN=sh")
    for name in ("keda", "keda-metrics-apiserver", "keda-admission-webhooks"):
        assert f"ghcr.io/kedacore/{name}:2.17.3" in out
        assert f"/ghcr.io/kedacore/{name}:2.17.3" in out
    rendered = set(_pod_images(_render_keda()))
    for img in rendered:
        assert img[len(REGISTRY):] in out, img


def test_keda_pg_secret_target():
    out = _make_n("keda-pg-secret")
    assert "secret/platform/worker-keda-pg" in out
    assert "openssl rand -hex 24" in out
    assert "kv-put.sh platform/worker-keda-pg" in out
    assert '"password"' in out


def test_keda_pg_role_least_privilege():
    out = _make_n("keda-pg-role")
    assert "exec -i -n platform postgres-0 -c postgres" in out
    assert "psql -U alpha -d alpha_app" in out
    assert "vault kv get -field=password secret/platform/worker-keda-pg" in out
    assert "IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'keda_reader')" in out
    assert "CREATE ROLE keda_reader LOGIN" in out
    assert "GRANT CONNECT ON DATABASE alpha_app TO keda_reader" in out
    assert "GRANT USAGE ON SCHEMA research TO keda_reader" in out
    assert "GRANT SELECT ON research.alpha_runs TO keda_reader" in out
    for bad in ("GRANT ALL", "INSERT", "UPDATE", "DELETE", "ALTER ROLE"):
        assert bad not in out, bad
    psql_argv = out.split("psql -U", 1)[1].split("\n", 1)[0]
    assert "PASSWORD" not in psql_argv and "PGPASSWORD" not in out
    assert " -c " not in psql_argv and psql_argv.count(" -v ") == 1 and "-v ON_ERROR_STOP=1" in psql_argv


def _stub_bin(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    kubectl = tmp_path / "kubectl"
    kubectl.write_text("#!/bin/sh\nwhile [ \"$1\" != \"--\" ]; do shift; done; shift\nexec \"$@\"\n")
    kubectl.chmod(0o755)
    init = tmp_path / "init.json"
    init.write_text('{"root_token": "dummy-root-token"}')
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    return bindir, kubectl, init, env


def _run_role(tmp_path, pw):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    bindir, kubectl, init, env = _stub_bin(tmp_path)
    stdin_log, argv_log = tmp_path / "psql_stdin.log", tmp_path / "psql_argv.log"
    (bindir / "vault").write_text(f"#!/bin/sh\nprintf '%s' '{pw}'\n")
    (bindir / "psql").write_text(f"#!/bin/sh\necho \"$@\" >> {argv_log}\ncat >> {stdin_log}\n")
    for f in ("vault", "psql"):
        (bindir / f).chmod(0o755)
    res = subprocess.run(["make", "-C", str(K8S_DIR), "keda-pg-role", f"KUBECTL={kubectl}",
                          f"VAULT_INIT_FILE={init}"], cwd=REPO_ROOT, capture_output=True, text=True, env=env)
    return res, stdin_log, argv_log


def test_keda_pg_role_password_only_via_stdin(tmp_path):
    pw = "c" * 48
    res, stdin_log, argv_log = _run_role(tmp_path, pw)
    assert res.returncode == 0, res.stderr
    sql = stdin_log.read_text()
    assert f"CREATE ROLE keda_reader LOGIN PASSWORD '{pw}'" in sql
    assert pw not in argv_log.read_text() and pw not in res.stdout and pw not in res.stderr
    assert "-d alpha_app" in argv_log.read_text()
    assert "DO $$ BEGIN" in sql and "END $$;" in sql
    assert not re.search(r"DO \d+ BEGIN|END \d+;", sql)
    assert "ALTER ROLE" not in sql


@pytest.mark.parametrize("pw", ["", "not-hex'; DROP ROLE x; --"])
def test_keda_pg_role_rejects_bad_password(tmp_path, pw):
    res, stdin_log, _ = _run_role(tmp_path, pw)
    assert res.returncode != 0
    assert not stdin_log.exists()


def test_keda_pg_secret_writes_via_stdin_not_argv(tmp_path):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    for state in ("MISSING", "EXISTS"):
        d = tmp_path / state
        d.mkdir()
        bindir, kubectl, init, env = _stub_bin(d)
        put_argv, put_stdin = d / "argv.log", d / "stdin.log"
        (bindir / "vault").write_text(f"""#!/bin/sh
if [ "$1 $2" = "kv get" ]; then
  if [ "{state}" = "MISSING" ]; then echo "No value found at secret/data/platform/worker-keda-pg" >&2; exit 2; fi
  exit 0
fi
# /tmp/kv.json cố định trong kv-put.sh, không override được
if [ "$1 $2" = "kv put" ]; then echo "$@" >> {put_argv}; cat /tmp/kv.json >> {put_stdin}; exit 0; fi
exit 9
""")
        (bindir / "vault").chmod(0o755)
        res = subprocess.run(["make", "-C", str(K8S_DIR), "keda-pg-secret", f"KUBECTL={kubectl}",
                              f"VAULT_INIT_FILE={init}"], cwd=REPO_ROOT, capture_output=True, text=True, env=env)
        assert res.returncode == 0, res.stdout + res.stderr
        if state == "EXISTS":
            assert not put_argv.exists()
            continue
        argv = put_argv.read_text()
        assert "secret/platform/worker-keda-pg" in argv
        m = re.search(r'"password": "([0-9a-f]{48})"', put_stdin.read_text())
        assert m
        pw = m.group(1)
        assert pw not in argv and pw not in res.stdout and pw not in res.stderr
