import json
from pathlib import Path
import re
import shutil
import subprocess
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


def _one(docs: list[dict], kind: str, name: str) -> dict:
    matched = [d for d in docs if d.get("kind") == kind and d.get("metadata", {}).get("name") == name]
    assert len(matched) == 1, f"Expected exactly 1 {kind} with name {name}, found {len(matched)}"
    return matched[0]


def _render_vault() -> list[dict]:
    return _helm_template(
        "vault",
        "k8s/charts/vault",
        "vault",
        values_file="k8s/charts/vault/values-override.yaml",
    )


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


def _run_make(
    tmp_path: Path, target: str, *args: str, **mock_opts
) -> tuple[MockLog, subprocess.CompletedProcess]:
    if shutil.which("make") is None:
        pytest.skip("make binary not found on host")
    argv_log = tmp_path / "mock_argv.log"
    stdin_log = tmp_path / "mock_stdin.log"
    state_file = tmp_path / "mock_pod_deleted"
    init_flag = "True" if mock_opts.get("initialized", False) else "False"

    mock_script = tmp_path / "mock_kubectl.py"
    mock_script_content = f"""#!/usr/bin/env python3
import sys
from pathlib import Path

argv_log = Path("{argv_log}")
stdin_log = Path("{stdin_log}")
state_file = Path("{state_file}")

args = sys.argv[1:]
args_str = " ".join(args)

with open(argv_log, "a") as f:
    f.write(args_str + "\\n")

stdin_data = ""
if not sys.stdin.isatty():
    stdin_data = sys.stdin.read()
    if stdin_data:
        with open(stdin_log, "a") as f:
            f.write(stdin_data)

# Status handling
if "status" in args:
    if {init_flag}:
        print('{{"initialized": true, "sealed": false}}')
        sys.exit(0)
    if state_file.exists():
        print('{{"initialized": true, "sealed": false}}')
        sys.exit(0)
    else:
        print('{{"initialized": false, "sealed": true}}')
        sys.exit(2)

# Operator init handling
if "operator" in args and "init" in args:
    print('{{"root_token": "ROOT-TOK-123", "unseal_keys_b64": ["UNSEAL-KEY-456"]}}')
    sys.exit(0)

# Delete pod handling
if "delete" in args:
    state_file.touch()
    print('pod "vault-0" deleted')
    sys.exit(0)

# Create secret dry-run
if "create" in args and "secret" in args:
    print('''apiVersion: v1
kind: Secret
metadata:
  name: vault-unseal-key
  namespace: vault
data:
  key: VU5TRUFMLUtFWS00NTY=
''')
    sys.exit(0)

# Apply
if "apply" in args:
    print('secret/vault-unseal-key created')
    sys.exit(0)

sys.exit(0)
"""
    mock_script.write_text(mock_script_content)
    mock_script.chmod(0o755)

    cmd = ["make", "-C", str(K8S_DIR), target, f"KUBECTL={mock_script}", *args]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
    return MockLog(argv_log, stdin_log), res


def test_no_injector_and_standalone_raft():
    docs = _render_vault()
    assert not [d for d in docs if "injector" in d["metadata"]["name"]]
    cm = _one(docs, "ConfigMap", "vault-config")
    cfg = next(iter(cm["data"].values()))
    assert 'storage "raft"' in cfg and 'path = "/vault/data"' in cfg
    assert "tls_disable = 1" in cfg and "ui = true" in cfg


def test_images_from_mirror_with_regcred():
    sts = _one(_render_vault(), "StatefulSet", "vault")
    pod = sts["spec"]["template"]["spec"]
    assert {"name": "regcred"} in pod["imagePullSecrets"]
    for c in pod["containers"]:
        assert c["image"] == "192.168.145.90:5000/hashicorp/vault:2.0.4"


def test_auto_unseal_sidecar():
    sts = _one(_render_vault(), "StatefulSet", "vault")
    side = [c for c in sts["spec"]["template"]["spec"]["containers"] if c["name"] == "auto-unseal"]
    assert len(side) == 1
    env = {e["name"]: e for e in side[0]["env"]}
    assert env["VAULT_ADDR"]["value"] == "http://127.0.0.1:8200"
    ref = env["UNSEAL_KEY"]["valueFrom"]["secretKeyRef"]
    assert ref == {"name": "vault-unseal-key", "key": "key", "optional": True}
    script = " ".join(side[0].get("command", []) + side[0].get("args", []))
    assert "key=-" in script
    assert not re.search(r"echo[^|]*UNSEAL_KEY", script)
    assert side[0]["resources"]["limits"] == {"cpu": "50m", "memory": "128Mi"}


def test_pvc_and_static_pv():
    sts = _one(_render_vault(), "StatefulSet", "vault")
    vct = sts["spec"]["volumeClaimTemplates"][0]
    assert vct["metadata"]["name"] == "data" and vct["spec"]["storageClassName"] == "nfs-storage"
    pv = yaml.safe_load((K8S_DIR / "infra/vault/pv.yaml").read_text())
    assert pv["spec"]["nfs"] == {"server": "192.168.145.103", "path": "/devops/vault"}
    assert pv["spec"]["claimRef"] == {"namespace": "vault", "name": "data-vault-0"}
    assert pv["spec"]["persistentVolumeReclaimPolicy"] == "Retain"


def test_vault_ingress():
    ing = yaml.safe_load((K8S_DIR / "infra/ingress/vault.yaml").read_text())
    rule = ing["spec"]["rules"][0]
    assert rule["host"] == "vault.sunstack.org" and ing["metadata"]["namespace"] == "vault"
    svc = rule["http"]["paths"][0]["backend"]["service"]
    assert svc == {"name": "vault", "port": {"number": 8200}}
    assert "nginx.ingress.kubernetes.io/auth-type" not in (ing["metadata"].get("annotations") or {})


def test_namespaces_and_regcred_loop():
    names = {d["metadata"]["name"] for d in yaml.safe_load_all((K8S_DIR / "infra/namespaces.yaml").read_text()) if d}
    assert {"vault", "external-secrets"} <= names
    out = _make_n("setup-registry-secret")
    assert "vault" in out and "external-secrets" in out


def test_vault_init_writes_file_and_secret_without_leaking(tmp_path):
    init_file = tmp_path / "init.json"
    log, res = _run_make(tmp_path, "vault-init", f"VAULT_INIT_FILE={init_file}")
    assert res.returncode == 0, res.stderr
    assert json.loads(init_file.read_text())["root_token"] == "ROOT-TOK-123"
    assert oct(init_file.stat().st_mode & 0o777) == "0o600"
    assert "UNSEAL-KEY-456" not in log.argv_text and "ROOT-TOK-123" not in log.argv_text
    assert "UNSEAL-KEY-456" not in res.stdout + res.stderr
    assert "UNSEAL-KEY-456" in log.stdin_text
    assert any("delete" in a and "vault-0" in a for a in log.calls)


def test_vault_init_refuses_when_file_exists(tmp_path):
    init_file = tmp_path / "init.json"
    init_file.write_text("{}")
    log, res = _run_make(tmp_path, "vault-init", f"VAULT_INIT_FILE={init_file}")
    assert res.returncode != 0 and init_file.read_text() == "{}"
    assert not any("operator init" in a for a in log.calls)


def test_vault_init_noop_when_already_initialized(tmp_path):
    log, res = _run_make(tmp_path, "vault-init", f"VAULT_INIT_FILE={tmp_path/'x.json'}", initialized=True)
    assert res.returncode == 0 and not any("operator init" in a for a in log.calls)
