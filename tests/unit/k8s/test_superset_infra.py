import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"


def _make_n(target):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    res = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return res.stdout


def _es():
    docs = [d for d in yaml.safe_load_all((K8S_DIR / "infra/external-secrets/superset.yaml").read_text()) if d]
    (d,) = [d for d in docs if d["metadata"]["name"] == "superset-env"]
    return d


def test_external_secret_superset_env():
    d = _es()
    assert d["metadata"]["namespace"] == "superset"
    assert d["spec"]["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
    assert d["spec"]["target"]["name"] == "superset-env"
    assert d["spec"]["target"]["creationPolicy"] == "Owner"
    assert d["spec"]["data"] == [
        {"secretKey": "SUPERSET_SECRET_KEY", "remoteRef": {"key": "superset/app", "property": "SECRET_KEY"}},
        {"secretKey": "DB_PASS", "remoteRef": {"key": "superset/app", "property": "DB_PASSWORD"}},
        {"secretKey": "OAUTH_CLIENT_SECRET",
         "remoteRef": {"key": "auth/keycloak-service-clients", "property": "SUPERSET_CLIENT_SECRET"}},
    ]


def test_external_secret_superset_env_connection_literals():
    tpl = _es()["spec"]["target"]["template"]
    assert tpl["mergePolicy"] == "Merge"
    assert tpl["data"] == {
        "DB_HOST": "postgres-service.platform.svc.cluster.local",
        "DB_PORT": "5432",
        "DB_USER": "superset",
        "DB_NAME": "superset",
        "REDIS_HOST": "redis.platform.svc.cluster.local",
        "REDIS_PORT": "6379",
    }


def test_apply_external_secrets_superset_target():
    out = _make_n("apply-external-secrets-superset")
    assert "external-secrets/superset.yaml" in out
    assert "wait --for=condition=Ready externalsecret superset-env -n superset" in out


def test_superset_secrets_target_idempotent():
    out = _make_n("superset-secrets")
    assert "vault kv get secret/superset/app" in out
    assert "No value found" in out
    assert "giữ nguyên" in out
    assert "openssl rand -base64 42" in out
    assert "openssl rand -hex 24" in out
    assert "kv-put.sh superset/app" in out
    snippets = re.findall(r"vault-exec\.sh '([^']*)'", out)
    assert snippets and not any("openssl" in sn for sn in snippets)
    assert '[ -n "$app_key" ] && [ -n "$db_pass" ]' in out
    assert not re.search(r'echo "\$\$?\w*(secret|pass|key)', out, re.I)


def test_superset_db_target():
    out = _make_n("superset-db")
    assert "exec -i -n platform postgres-0 -c postgres" in out
    assert "psql -U alpha -d postgres" in out
    assert "vault kv get -field=DB_PASSWORD secret/superset/app" in out
    assert "IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'superset')" in out
    assert "CREATE ROLE superset LOGIN PASSWORD" in out
    assert "CREATE DATABASE superset OWNER superset" in out
    assert "WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'superset')" in out
    assert r"\gexec" in out
    assert "ALTER ROLE" not in out
    psql_argv = out.split("psql -U", 1)[1].split("\n", 1)[0]
    assert "PASSWORD" not in psql_argv and "PGPASSWORD" not in out
    assert " -c " not in psql_argv and psql_argv.count(" -v ") == 1 and "-v ON_ERROR_STOP=1" in psql_argv


def _run_db(tmp_path, role_exists, db_exists, pw="a" * 48):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stdin_log, argv_log = tmp_path / "psql_stdin.log", tmp_path / "psql_argv.log"
    (bindir / "vault").write_text(f"#!/bin/sh\nprintf '%s' '{pw}'\n")
    (bindir / "psql").write_text(f"#!/bin/sh\necho \"$@\" >> {argv_log}\ncat >> {stdin_log}\n")
    for f in ("vault", "psql"):
        (bindir / f).chmod(0o755)
    kubectl = tmp_path / "kubectl"
    kubectl.write_text("#!/bin/sh\nwhile [ \"$1\" != \"--\" ]; do shift; done; shift\nexec \"$@\"\n")
    kubectl.chmod(0o755)
    init = tmp_path / "init.json"
    init.write_text('{"root_token": "dummy-root-token"}')
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    res = subprocess.run(["make", "-C", str(K8S_DIR), "superset-db", f"KUBECTL={kubectl}",
                          f"VAULT_INIT_FILE={init}"], cwd=REPO_ROOT, capture_output=True, text=True, env=env)
    return res, stdin_log, argv_log


def test_superset_db_password_only_via_stdin(tmp_path):
    pw = "b" * 48
    res, stdin_log, argv_log = _run_db(tmp_path, True, True, pw=pw)
    assert res.returncode == 0, res.stderr
    sql = stdin_log.read_text()
    assert f"PASSWORD '{pw}'" in sql
    assert pw not in argv_log.read_text() and pw not in res.stdout and pw not in res.stderr
    assert "ALTER ROLE" not in sql
    assert "DO $$ BEGIN" in sql and "END $$;" in sql
    assert not re.search(r"DO \d+ BEGIN|END \d+;", sql)


def test_superset_db_rejects_empty_password(tmp_path):
    res, stdin_log, _ = _run_db(tmp_path, True, True, pw="")
    assert res.returncode != 0
    assert not stdin_log.exists()


def test_superset_secrets_writes_via_stdin_not_argv(tmp_path):
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    for state in ("MISSING", "EXISTS"):
        d = tmp_path / state
        d.mkdir()
        bindir = d / "bin"
        bindir.mkdir()
        put_argv, put_stdin = d / "argv.log", d / "stdin.log"
        (bindir / "vault").write_text(f"""#!/bin/sh
if [ "$1 $2" = "kv get" ]; then
  if [ "{state}" = "MISSING" ]; then echo "No value found at secret/data/superset/app" >&2; exit 2; fi
  exit 0
fi
# /tmp/kv.json cố định trong kv-put.sh (ngoài danh sách file), không override được
if [ "$1 $2" = "kv put" ]; then echo "$@" >> {put_argv}; cat /tmp/kv.json >> {put_stdin}; exit 0; fi
exit 9
""")
        (bindir / "vault").chmod(0o755)
        kubectl = d / "kubectl"
        kubectl.write_text("#!/bin/sh\nwhile [ \"$1\" != \"--\" ]; do shift; done; shift\nexec \"$@\"\n")
        kubectl.chmod(0o755)
        init = d / "init.json"
        init.write_text('{"root_token": "dummy-root-token"}')
        env = {"PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(d)}
        res = subprocess.run(["make", "-C", str(K8S_DIR), "superset-secrets", f"KUBECTL={kubectl}",
                              f"VAULT_INIT_FILE={init}"], cwd=REPO_ROOT, capture_output=True, text=True, env=env)
        assert res.returncode == 0, res.stderr
        if state == "EXISTS":
            assert not put_argv.exists()
        else:
            body = put_stdin.read_text()
            m_key = re.search(r'"SECRET_KEY": "([^"]+)"', body)
            m_pw = re.search(r'"DB_PASSWORD": "([0-9a-f]{48})"', body)
            assert m_key and m_pw
            argv = put_argv.read_text()
            for v in (m_key.group(1), m_pw.group(1)):
                assert v not in argv and v not in res.stdout and v not in res.stderr
