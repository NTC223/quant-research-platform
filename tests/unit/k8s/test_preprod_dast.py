import re
import subprocess
import tomllib
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
INFRA = K8S_DIR / "infra"
VALUES_DEPLOY = K8S_DIR / "charts" / "gitlab-runner" / "values-deploy.yaml"


def _docs(p):
    return [d for d in yaml.safe_load_all(p.read_text()) if d]


def test_ci_deploy_quota_dast():
    text = (INFRA / "gitlab-runner" / "quota.yaml").read_text()
    (q,) = [d for d in _docs(INFRA / "gitlab-runner" / "quota.yaml")
            if d["kind"] == "ResourceQuota" and d["metadata"]["namespace"] == "ci-deploy"]
    assert q["spec"]["hard"]["limits.memory"] == "5Gi"
    assert q["spec"]["hard"]["requests.memory"] == "3Gi"
    assert 2 * (2048 + 128) <= 5 * 1024 and 2 * (1024 + 128) <= 3 * 1024


def test_deploy_runner_overwrite_and_aliases():
    cfg = tomllib.loads(yaml.safe_load(VALUES_DEPLOY.read_text())["runners"]["config"])
    k = cfg["runners"][0]["kubernetes"]
    assert k["memory_limit_overwrite_max_allowed"] == "2Gi"
    assert k["memory_request_overwrite_max_allowed"] == "1Gi"
    (alias,) = k["host_aliases"]
    assert alias["ip"] == "192.168.145.105"
    assert alias["hostnames"] == ["alpha.preprod.local", "portal.preprod.local"]
    mounts = {v["name"]: v for v in k["volumes"]["secret"]}
    assert mounts["preprod-test-creds"]["mount_path"] == "/preprod-test"
    assert mounts["preprod-test-creds"]["read_only"] is True
    assert mounts["preprod-kubeconfig"]["mount_path"] == "/preprod"


def test_preprod_test_creds_es():
    docs = _docs(INFRA / "external-secrets" / "gitlab-runner.yaml")
    es = next(d for d in docs if d["metadata"]["name"] == "preprod-test-creds")
    assert es["kind"] == "ExternalSecret"
    assert es["metadata"]["namespace"] == "ci-deploy"
    assert es["spec"]["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
    assert es["spec"]["target"]["name"] == "preprod-test-creds"
    got = {d["secretKey"]: (d["remoteRef"]["key"], d["remoteRef"]["property"]) for d in es["spec"]["data"]}
    assert got == {
        "CLIENT_ID": ("auth/oauth2-proxy-client-secret", "client-id"),
        "CLIENT_SECRET": ("auth/oauth2-proxy-client-secret", "client-secret"),
        "LOADTEST_PASSWORD": ("gitlab-runner/loadtest", "password"),
    }


def test_mirror_zap_k6():
    out = subprocess.run(["make", "-n", "-C", str(K8S_DIR), "mirror-ci-images"],
                         capture_output=True, text=True, check=True,
                         env={"PATH": "/usr/bin:/bin:/usr/local/bin", "DOCKER_BIN": "docker"}).stdout
    for img in ("zaproxy/zap-stable:2.16.1", "grafana/k6:0.54.0"):
        assert re.search(rf"docker pull {re.escape(img)}\b", out), img
        assert f"${{REGISTRY_PUSH}}/docker.io/{img}" in out, img


def test_preprod_k6_thresholds_exact():
    js = (REPO_ROOT / "loadtest" / "k6" / "preprod.js").read_text()
    code = "\n".join(l for l in js.splitlines() if not l.lstrip().startswith("//"))
    assert re.search(r'executor:\s*"constant-arrival-rate"', code)
    assert re.search(r"rate:\s*10\b", code)
    assert re.search(r'timeUnit:\s*"1s"', code)
    assert re.search(r'duration:\s*"2m"', code)
    assert re.search(r"preAllocatedVUs:\s*10\b", code)
    block = re.search(r"thresholds:\s*\{(.*?)\}", code, re.S)[1]
    lines = [l.strip() for l in block.strip().splitlines() if l.strip()]
    assert lines == [
        'http_req_duration: ["p(95)<1000"],',
        'http_req_failed: ["rate<0.01"],',
        'token_errors: ["count==0"],',
    ]
    assert "abortOnFail" not in code


def test_preprod_setup_abort_paths():
    js = (REPO_ROOT / "loadtest" / "k6" / "preprod.js").read_text()
    code = "\n".join(l for l in js.splitlines() if not l.lstrip().startswith("//"))
    setup = re.search(r"export function setup\(\) \{(.*?)\n\}", code, re.S)[1]
    assert 'from "k6/execution"' in code
    assert setup.count("exec.test.abort(") == 3
    i_users = setup.index("__ENV.USERS")
    i_ep = setup.index("ENDPOINTS.length === 0")
    i_mint = setup.index("mintAll()")
    i_tok = setup.index("tokens.some(")
    assert i_users < i_mint and i_ep < i_mint < i_tok
    assert re.search(r"users >= 1 && users <= 3", setup)
    assert re.search(r"!t \|\| !t\.access", setup)
    for m in re.findall(r"exec\.test\.abort\((.*?)\)", setup):
        assert not re.search(r"PASSWORD|SECRET|\$\{", m)


def test_deploy_waits_for_preprod_secrets_before_helm():
    out = subprocess.run(["make", "-n", "-C", str(K8S_DIR), "deploy-gitlab-runner"],
                         capture_output=True, text=True, check=True).stdout
    w = out.index("externalsecret preprod-test-creds preprod-kubeconfig -n ci-deploy --timeout=120s")
    assert w < out.index("-f ", out.index("upgrade --install gitlab-runner-deploy") if "upgrade --install gitlab-runner-deploy" in out else w)
