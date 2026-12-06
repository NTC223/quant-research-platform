import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
INFRA = K8S_DIR / "infra"
SCRIPT = INFRA / "coredns" / "gitlab_rewrite.py"

_spec = importlib.util.spec_from_file_location("gitlab_rewrite", SCRIPT)
gr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gr)

COREFILE = """.:53 {
    errors
    health {
       lameduck 5s
    }
    ready
    kubernetes cluster.local in-addr.arpa ip6.arpa {
       pods insecure
       fallthrough in-addr.arpa ip6.arpa
       ttl 30
    }
    prometheus :9153
    forward . /etc/resolv.conf {
       max_concurrent 1000
    }
    cache 30
    loop
    reload
    loadbalance
}
"""


def _docs(path: Path) -> list:
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def _make_n(*args: str) -> str:
    return subprocess.run(["make", "-n", "-C", str(K8S_DIR), *args],
                          capture_output=True, text=True, check=True).stdout


def test_rewrite_inserted_before_kubernetes_block():
    out = gr.add_gitlab_rewrite(COREFILE).split("\n")
    idx = [i for i, ln in enumerate(out) if gr.REWRITE_LINE in ln]
    assert len(idx) == 1
    k8s = next(i for i, ln in enumerate(out) if ln.strip().startswith("kubernetes cluster.local"))
    assert idx[0] < k8s
    assert out[idx[0]] == "    " + gr.REWRITE_LINE


def test_rewrite_idempotent():
    once = gr.add_gitlab_rewrite(COREFILE)
    assert gr.add_gitlab_rewrite(once) == once
    assert once.count(gr.REWRITE_LINE) == 1


def test_rewrite_rejects_corefile_without_kubernetes_block():
    with pytest.raises(ValueError):
        gr.add_gitlab_rewrite(".:53 {\n    errors\n    forward . /etc/resolv.conf\n}\n")


def test_rewrite_line_has_answer_auto():
    assert gr.REWRITE_LINE.endswith("answer auto")
    assert "rewrite name exact gitlab.sunstack.org ingress-nginx-controller.ingress-nginx.svc.cluster.local" \
        in gr.REWRITE_LINE


def test_make_target_pipes_through_script():
    out = _make_n("coredns-gitlab-rewrite")
    assert "get configmap coredns" in out and "gitlab_rewrite.py" in out
    assert "apply -f -" in out and "rollout status deployment/coredns" in out


def test_ci_namespaces_declared():
    ns = {d["metadata"]["name"]: d for d in _docs(INFRA / "namespaces.yaml") if d["kind"] == "Namespace"}
    for name in ("gitlab-runner", "ci-jobs", "ci-deploy"):
        assert ns[name]["metadata"]["labels"] == {"name": name, "purpose": "ci"}


def _runner_docs() -> list:
    docs = []
    for f in sorted((INFRA / "gitlab-runner").glob("*.yaml")):
        docs += _docs(f)
    return docs


def test_cluster_scoped_rbac_only_pv_read():
    cr = [d for d in _runner_docs() if d["kind"] == "ClusterRole"]
    crb = [d for d in _runner_docs() if d["kind"] == "ClusterRoleBinding"]
    assert [d["metadata"]["name"] for d in cr] == ["ci-deployer-pv-read"]
    assert cr[0]["rules"] == [{"apiGroups": [""], "resources": ["persistentvolumes"], "verbs": ["get"],
                               "resourceNames": ["postgres-pv", "redis-pvc-pv"]}]
    assert [d["metadata"]["name"] for d in crb] == ["ci-deployer-pv-read"]
    assert crb[0]["roleRef"] == {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole",
                                 "name": "ci-deployer-pv-read"}
    assert crb[0]["subjects"] == [{"kind": "ServiceAccount", "name": "ci-deployer", "namespace": "ci-deploy"}]


def test_pv_read_names_match_platform_chart():
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    out = subprocess.run(["helm", "template", "alpha-platform", str(K8S_DIR / "charts/platform"), "-n", "platform"],
                         capture_output=True, text=True, check=True).stdout
    rendered = [d for d in yaml.safe_load_all(out) if d]
    cluster_scoped = {(d["kind"], d["metadata"]["name"]) for d in rendered if "namespace" not in d["metadata"]
                      and d["kind"] in {"PersistentVolume", "ClusterRole", "ClusterRoleBinding", "StorageClass",
                                        "PriorityClass", "IngressClass", "Namespace"}}
    cr = next(d for d in _runner_docs() if d["kind"] == "ClusterRole")
    assert cluster_scoped == {("PersistentVolume", n) for n in cr["rules"][0]["resourceNames"]}


def test_ci_build_has_no_bindings():
    for d in _runner_docs():
        if d["kind"] == "RoleBinding":
            for s in d.get("subjects", []):
                assert s["name"] != "ci-build"


def test_ci_deployer_edit_only_app_namespaces():
    rbs = [d for d in _runner_docs() if d["kind"] == "RoleBinding" and d["metadata"]["name"] == "ci-deployer-edit"]
    assert {d["metadata"]["namespace"] for d in rbs} == {"platform", "portal", "airflow"}
    for d in rbs:
        assert d["roleRef"]["kind"] == "ClusterRole" and d["roleRef"]["name"] == "edit"
        assert d["subjects"] == [{"kind": "ServiceAccount", "name": "ci-deployer", "namespace": "ci-deploy"}]


def test_executor_role_bound_to_matching_manager():
    rbs = {d["metadata"]["namespace"]: d for d in _runner_docs()
           if d["kind"] == "RoleBinding" and d["metadata"]["name"] == "runner-executor"}
    assert set(rbs) == {"ci-jobs", "ci-deploy"}
    expect = {"ci-jobs": "gitlab-runner-build", "ci-deploy": "gitlab-runner-deploy"}
    for ns, rb in rbs.items():
        assert rb["roleRef"] == {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "runner-executor"}
        assert rb["subjects"] == [{"kind": "ServiceAccount", "name": expect[ns], "namespace": "gitlab-runner"}]
    roles = {d["metadata"]["namespace"] for d in _runner_docs()
             if d["kind"] == "Role" and d["metadata"]["name"] == "runner-executor"}
    assert roles == {"ci-jobs", "ci-deploy"}


def test_ci_deployer_rbac_role_in_platform_and_airflow():
    roles = {d["metadata"]["namespace"] for d in _runner_docs()
             if d["kind"] == "Role" and d["metadata"]["name"] == "ci-deployer-rbac"}
    rbs = {d["metadata"]["namespace"] for d in _runner_docs()
           if d["kind"] == "RoleBinding" and d["metadata"]["name"] == "ci-deployer-rbac"}
    assert roles == rbs == {"platform", "airflow"}


def test_quota_and_limitrange():
    docs = _runner_docs()
    for ns in ("ci-jobs", "ci-deploy"):
        quotas = [d for d in docs if d["kind"] == "ResourceQuota" and d["metadata"]["namespace"] == ns]
        lrs = [d for d in docs if d["kind"] == "LimitRange" and d["metadata"]["namespace"] == ns]
        assert len(quotas) == 1 and len(lrs) == 1
        (lim,) = lrs[0]["spec"]["limits"]
        for k in ("cpu", "memory", "ephemeral-storage"):
            assert k in lim["default"] and k in lim["defaultRequest"]


def test_ci_default_deny():
    pols = _docs(INFRA / "network-policies" / "gitlab-runner.yaml")
    assert {p["metadata"]["namespace"] for p in pols} == {"gitlab-runner", "ci-jobs", "ci-deploy"}
    for p in pols:
        assert p["metadata"]["name"] == "default-deny"
        assert p["spec"]["podSelector"] == {}
        assert p["spec"]["policyTypes"] == ["Ingress"]


def test_ci_low_priority_class():
    (pc,) = _docs(INFRA / "gitlab-runner" / "priority-class.yaml")
    assert pc["kind"] == "PriorityClass" and pc["metadata"]["name"] == "ci-low"
    assert pc["value"] < 0 and pc["preemptionPolicy"] == "Never" and pc["globalDefault"] is False


def test_makefile_declares_ci_namespaces():
    out = subprocess.run(["make", "-C", str(K8S_DIR), "-pn", "help"], capture_output=True, text=True).stdout
    for line in ("NS_GITLAB_RUNNER = gitlab-runner", "NS_CI_JOBS = ci-jobs", "NS_CI_DEPLOY = ci-deploy"):
        assert line in out


def _env(tmp_path, build="glrt-build", deploy="glrt-deploy") -> Path:
    f = tmp_path / "env"
    f.write_text(f"GITLAB_RUNNER_BUILD_TOKEN={build}\nGITLAB_RUNNER_DEPLOY_TOKEN={deploy}\n")
    return f


def test_external_secrets_paths():
    docs = _docs(INFRA / "external-secrets" / "gitlab-runner.yaml")
    assert len(docs) == 5 and all(d["kind"] == "ExternalSecret" for d in docs)
    pk = next(d for d in docs if d["metadata"]["name"] == "preprod-kubeconfig")
    assert pk["metadata"]["namespace"] == "ci-deploy"
    assert pk["spec"]["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
    assert pk["spec"]["target"]["name"] == "preprod-kubeconfig"
    (pref,) = pk["spec"]["data"]
    assert pref["secretKey"] == "kubeconfig"
    assert pref["remoteRef"]["key"] == "gitlab-runner/preprod-kubeconfig"
    got = {}
    for d in docs:
        if d["metadata"]["name"] in ("registry-push", "preprod-kubeconfig", "preprod-test-creds"):
            continue
        assert d["metadata"]["namespace"] == "gitlab-runner"
        assert d["spec"]["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
        assert d["spec"]["target"]["creationPolicy"] == "Owner"
        tpl = d["spec"]["target"]["template"]["data"]
        assert "runner-token" in tpl and tpl["runner-registration-token"] == ""
        (ref,) = d["spec"]["data"]
        assert ref["remoteRef"]["property"] == "runner-token"
        got[d["spec"]["target"]["name"]] = ref["remoteRef"]["key"]
    assert got == {"runner-build-token": "gitlab-runner/build-token",
                   "runner-deploy-token": "gitlab-runner/deploy-token"}


def test_runner_tokens_target(tmp_path):
    out = _make_n("runner-tokens", f"ENV_FILE={_env(tmp_path)}")
    assert "kv-put.sh gitlab-runner/build-token" in out
    assert "kv-put.sh gitlab-runner/deploy-token" in out
    assert "force-sync=" in out
    assert "rollout restart deployment/$d" in out
    assert "gitlab-runner-build" in out and "gitlab-runner-deploy" in out
    assert "get deployment $d" in out


def test_runner_tokens_accepts_valid_tokens_and_feeds_vault(tmp_path):
    log = tmp_path / "calls"
    log.mkdir()
    fake = tmp_path / "fake-kv-put.sh"
    fake.write_text(
        '#!/bin/sh\n'
        'n=$(ls "%s" | wc -l)\n'
        'printf "%%s" "$*" > "%s/$n.argv"\n'
        'cat > "%s/$n.stdin"\n' % (log, log, log))
    fake.chmod(0o755)
    env = _env(tmp_path, build="glrt-aaa", deploy="glrt-bbb")
    res = subprocess.run(["make", "-C", str(K8S_DIR), "runner-tokens", f"ENV_FILE={env}", "KUBECTL=false",
                          f"KV_PUT={fake}"], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "glrt-" not in res.stderr, res.stderr
    argvs = {p.stem: p.read_text() for p in log.glob("*.argv")}
    stdins = {p.stem: json.loads(p.read_text()) for p in log.glob("*.stdin")}
    assert len(argvs) == 2
    by_path = {argvs[k].strip(): stdins[k] for k in argvs}
    assert by_path == {"gitlab-runner/build-token": {"runner-token": "glrt-aaa"},
                       "gitlab-runner/deploy-token": {"runner-token": "glrt-bbb"}}
    assert not any("glrt-" in a for a in argvs.values())


@pytest.mark.parametrize("which", ["build", "deploy"])
def test_runner_tokens_requires_glrt_prefix(tmp_path, which):
    env = _env(tmp_path, build="bad" if which == "build" else "glrt-ok",
               deploy="bad" if which == "deploy" else "glrt-ok")
    res = subprocess.run(["make", "-C", str(K8S_DIR), "runner-tokens", f"ENV_FILE={env}", "KUBECTL=false"],
                         capture_output=True, text=True)
    assert res.returncode != 0
    assert "glrt-" in res.stderr
    assert "bad" not in res.stderr


def test_registry_ca_configmap_target():
    out = _make_n("registry-ca-configmap")
    assert "create configmap registry-ca -n ci-jobs" in out
    assert "--dry-run=client -o yaml" in out and "apply -f -" in out
    assert "/usr/local/share/ca-certificates/registry-ca.crt" in out


import re
import shutil
import tomllib

CHART = K8S_DIR / "charts" / "gitlab-runner"
LOCAL_REGISTRY = "192.168.145.90:5000/"
RUNNERS = {
    "build": {"namespace": "ci-jobs", "sa": "ci-build"},
    "deploy": {"namespace": "ci-deploy", "sa": "ci-deployer"},
}

needs_helm = pytest.mark.skipif(shutil.which("helm") is None, reason="helm không có trên PATH")


def _render(which: str) -> list:
    out = subprocess.run(
        ["helm", "template", f"gitlab-runner-{which}", str(CHART), "--namespace", "gitlab-runner",
         "-f", str(CHART / f"values-{which}.yaml")],
        capture_output=True, text=True, check=True).stdout
    return [d for d in yaml.safe_load_all(out) if d]


def _render_text(which: str) -> str:
    return subprocess.run(
        ["helm", "template", f"gitlab-runner-{which}", str(CHART), "--namespace", "gitlab-runner",
         "-f", str(CHART / f"values-{which}.yaml")],
        capture_output=True, text=True, check=True).stdout


def _runner_toml(which: str) -> dict:
    (cm,) = [d for d in _render(which) if d["kind"] == "ConfigMap"]
    return tomllib.loads(cm["data"]["config.template.toml"])


def _k8s_cfg(which: str) -> dict:
    return _runner_toml(which)["runners"][0]["kubernetes"]


def _to_mib(q: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(Mi|Gi)", q)
    assert m, f"không phân tích được {q!r}"
    return float(m[1]) * (1024 if m[2] == "Gi" else 1)


def test_chart_vendored_version():
    chart = yaml.safe_load((CHART / "Chart.yaml").read_text())
    assert chart["version"] == "0.94.2"
    assert chart["appVersion"] == "19.5.2"


@needs_helm
@pytest.mark.parametrize("which", ["build", "deploy"])
def test_runner_namespaces_and_sa(which):
    cfg = _k8s_cfg(which)
    assert cfg["namespace"] == RUNNERS[which]["namespace"]
    assert cfg["service_account"] == RUNNERS[which]["sa"]


@needs_helm
@pytest.mark.parametrize("which", ["build", "deploy"])
def test_no_privileged(which):
    assert "privileged = true" not in _render_text(which)
    assert _k8s_cfg(which)["privileged"] is False


@needs_helm
@pytest.mark.parametrize("which", ["build", "deploy"])
def test_all_images_from_local_registry(which):
    text = _render_text(which)
    images = re.findall(r"^\s*-?\s*image:\s*\"?([^\s\"]+)", text, flags=re.M)
    assert images, "render không có image nào"
    cfg = _k8s_cfg(which)
    images += [cfg["image"], cfg["helper_image"]]
    bad = [i for i in images if not i.startswith(LOCAL_REGISTRY)]
    assert not bad, bad


@needs_helm
@pytest.mark.parametrize("which", ["build", "deploy"])
def test_jobs_low_priority_no_remote_affinity(which):
    assert "affinity" not in _k8s_cfg(which)
    assert _k8s_cfg(which)["priority_class_name"] == "ci-low"
    (dep,) = [d for d in _render(which) if d["kind"] == "Deployment"]
    spec = dep["spec"]["template"]["spec"]
    assert spec["priorityClassName"] == "ci-low"
    assert "alpha.sunstack.org/site" not in yaml.safe_dump(spec.get("affinity") or {})


@needs_helm
def test_build_mounts_registry_ca_deploy_does_not():
    assert "registry-ca" in _render_text("build")
    assert "registry-ca" not in _render_text("deploy")
    (vol,) = _k8s_cfg("build")["volumes"]["config_map"]
    assert vol["name"] == "registry-ca" and vol["mount_path"] == "/kaniko/registry-ca"


@pytest.mark.parametrize("which", ["build", "deploy"])
def test_gitlab_url_internal_name(which):
    vals = yaml.safe_load((CHART / f"values-{which}.yaml").read_text())
    assert vals["gitlabUrl"] == "https://gitlab.sunstack.org"
    assert "clone_url" not in (CHART / f"values-{which}.yaml").read_text().replace("không clone_url", "")
    cfg_text = vals["runners"]["config"]
    for key in ("tags", "locked", "run_untagged", "runUntagged"):
        assert key not in vals["runners"] and f"{key} =" not in cfg_text


@pytest.mark.parametrize("which", ["build", "deploy"])
def test_values_wire_sa_secret_and_regcred(which):
    vals = yaml.safe_load((CHART / f"values-{which}.yaml").read_text())
    assert vals["rbac"]["create"] is False and vals["serviceAccount"]["create"] is False
    assert vals["serviceAccount"]["name"] == f"gitlab-runner-{which}"
    assert vals["runners"]["secret"] == f"runner-{which}-token"
    assert vals["imagePullSecrets"] == [{"name": "regcred"}]
    assert vals["concurrent"] == {"build": 2, "deploy": 1}[which]


def test_mirror_ci_images_target():
    if not shutil.which("docker"):
        pytest.skip("docker không có trên PATH")
    out = _make_n("mirror-ci-images")
    for img in ("registry.gitlab.com/gitlab-org/gitlab-runner:alpine-v19.5.2",
                "registry.gitlab.com/gitlab-org/gitlab-runner/gitlab-runner-helper:x86_64-v19.5.2",
                "gcr.io/kaniko-project/executor:v1.24.0-debug"):
        if "kaniko" not in img:
            assert f"docker pull {img}" in out, img
        assert re.search(rf"docker push \S*{re.escape(img)}", out), img


def test_deploy_target_order():
    out = _make_n("deploy-gitlab-runner")
    steps = [
        "apply -f " + str(INFRA / "namespaces.yaml"),
        "apply -f " + str(INFRA / "gitlab-runner") + "/",
        "network-policies/gitlab-runner.yaml",
        "external-secrets/gitlab-runner.yaml",
        "wait --for=condition=Ready externalsecret runner-build-token runner-deploy-token -n gitlab-runner",
        "wait --for=condition=Ready externalsecret registry-push -n ci-jobs",
        "kubectl apply -n gitlab-runner -f -",
        "kubectl apply -n ci-jobs -f -",
        "kubectl apply -n ci-deploy -f -",
        "registry-ca-configmap",
        "upgrade --install gitlab-runner-build",
        "values-build.yaml \\\n  --wait",
        "upgrade --install gitlab-runner-deploy",
        "values-deploy.yaml \\\n  --wait",
    ]
    pos = -1
    for s in steps:
        nxt = out.find(s, pos + 1)
        assert nxt > pos, f"thiếu hoặc sai thứ tự: {s!r}"
        pos = nxt
    assert out.count("helm upgrade --install") == 2


def test_status_and_uninstall_targets():
    assert "gitlab-runner-build" in _make_n("uninstall-gitlab-runner")
    assert "gitlab-runner-deploy" in _make_n("uninstall-gitlab-runner")
    assert "get pods" in _make_n("status-gitlab-runner")


def _to_milli_cpu(q: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(m?)", q)
    assert m, f"không phân tích được {q!r}"
    return float(m[1]) * (1 if m[2] else 1000)


@needs_helm
def test_build_job_limits_fit_quota():
    cfg = _k8s_cfg("build")
    per_job_limit_mem = sum(_to_mib(cfg[k]) for k in ("memory_limit", "helper_memory_limit", "service_memory_limit"))
    per_job_req_mem = (_to_mib(cfg["memory_request"]) + _to_mib(cfg["helper_memory_request"])
                       + _to_mib(cfg.get("service_memory_request", cfg["service_memory_limit"])))
    per_job_req_cpu = (_to_milli_cpu(cfg["cpu_request"]) + _to_milli_cpu(cfg["helper_cpu_request"])
                       + _to_milli_cpu(cfg.get("service_cpu_request", cfg["service_cpu_limit"])))
    concurrent = yaml.safe_load((CHART / "values-build.yaml").read_text())["concurrent"]
    pods = concurrent + 1
    (quota,) = [d for d in _runner_docs() if d["kind"] == "ResourceQuota" and d["metadata"]["namespace"] == "ci-jobs"]
    hard = quota["spec"]["hard"]
    assert per_job_limit_mem * pods <= _to_mib(hard["limits.memory"])
    assert per_job_req_mem * pods <= _to_mib(hard["requests.memory"])
    assert per_job_req_cpu * pods <= _to_milli_cpu(str(hard["requests.cpu"]))
    assert pods <= int(hard["pods"])


@needs_helm
def test_deploy_job_limits_fit_quota():
    cfg = _k8s_cfg("deploy")
    per_job = _to_mib(cfg["memory_limit"]) + _to_mib(cfg["helper_memory_limit"])
    (quota,) = [d for d in _runner_docs() if d["kind"] == "ResourceQuota" and d["metadata"]["namespace"] == "ci-deploy"]
    assert per_job * 1 <= _to_mib(quota["spec"]["hard"]["limits.memory"])


def test_kaniko_pinned_by_local_digest():
    mk = (K8S_DIR / "Makefile").read_text()
    local = re.search(r"^KANIKO_LOCAL_DIGEST\s*\?=\s*(sha256:[0-9a-f]{64})", mk, re.M)[1]
    upstream = re.search(r"^KANIKO_UPSTREAM_DIGEST\s*\?=\s*(sha256:[0-9a-f]{64})", mk, re.M)[1]
    assert local != upstream
    vals = yaml.safe_load((CHART / "values-build.yaml").read_text())
    img = tomllib.loads(vals["runners"]["config"])["runners"][0]["kubernetes"]["image"]
    assert "@sha256:" in img and img.endswith("@" + local)


def test_mirror_ci_images_pulls_kaniko_by_upstream_digest():
    if not shutil.which("docker"):
        pytest.skip("docker không có trên PATH")
    mk = (K8S_DIR / "Makefile").read_text()
    upstream = re.search(r"^KANIKO_UPSTREAM_DIGEST\s*\?=\s*(sha256:[0-9a-f]{64})", mk, re.M)[1]
    out = _make_n("mirror-ci-images")
    assert f"docker pull gcr.io/kaniko-project/executor@{upstream}" in out
    assert "$(KANIKO" not in out


def test_runner_tokens_fails_when_kv_put_fails(tmp_path):
    fake = tmp_path / "fail-kv-put.sh"
    fake.write_text('#!/bin/sh\ncat >/dev/null\necho "kv-put FAIL" >&2\nexit 1\n')
    fake.chmod(0o755)
    kubectl = tmp_path / "kubectl-spy"
    marker = tmp_path / "kubectl.calls"
    kubectl.write_text('#!/bin/sh\necho "$*" >> %s\nexit 0\n' % marker)
    kubectl.chmod(0o755)
    env = _env(tmp_path, build="glrt-aaa", deploy="glrt-bbb")
    res = subprocess.run(["make", "-C", str(K8S_DIR), "runner-tokens", f"ENV_FILE={env}", f"KUBECTL={kubectl}",
                          f"KV_PUT={fake}"], capture_output=True, text=True)
    assert res.returncode != 0
    assert "kv-put FAIL" in res.stderr
    assert not marker.exists(), marker.read_text()
    assert "glrt-" not in res.stderr


@needs_helm
def test_service_account_token_automount():
    assert _k8s_cfg("build")["automount_service_account_token"] is False
    assert _k8s_cfg("deploy")["automount_service_account_token"] is True


def test_mirror_ci_images_phony_declared_once():
    assert (K8S_DIR / "Makefile").read_text().count(".PHONY: mirror-ci-images") == 1


def test_registry_push_external_secret():
    docs = _docs(INFRA / "external-secrets" / "gitlab-runner.yaml")
    (d,) = [x for x in docs if x["metadata"]["name"] == "registry-push"]
    assert d["kind"] == "ExternalSecret" and d["metadata"]["namespace"] == "ci-jobs"
    assert d["spec"]["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
    tgt = d["spec"]["target"]
    assert tgt["name"] == "registry-push" and tgt["creationPolicy"] == "Owner"
    assert tgt["template"]["type"] == "kubernetes.io/dockerconfigjson"
    assert "192.168.145.90:5000" in tgt["template"]["data"][".dockerconfigjson"]
    refs = {r["secretKey"]: (r["remoteRef"]["key"], r["remoteRef"]["property"]) for r in d["spec"]["data"]}
    assert refs == {"username": ("gitlab-runner/registry-push", "username"),
                    "password": ("gitlab-runner/registry-push", "password")}


@needs_helm
def test_build_mounts_registry_push_deploy_does_not():
    (vol,) = _k8s_cfg("build")["volumes"]["secret"]
    assert vol["name"] == "registry-push" and vol["mount_path"] == "/kaniko/.docker"
    assert vol["items"] == {".dockerconfigjson": "config.json"}
    assert "registry-push" not in _render_text("deploy")


_PUSH_PW = 'p"a\\$s\'w'


def _push_env(tmp_path, user="ci-push", pw=_PUSH_PW) -> Path:
    import shlex
    f = tmp_path / "env"
    lines = []
    if user is not None:
        lines.append(f"CI_REGISTRY_USER={shlex.quote(user)}")
    if pw is not None:
        lines.append(f"CI_REGISTRY_PASSWORD={shlex.quote(pw)}")
    f.write_text("\n".join(lines) + "\n")
    return f


def _fake_kv_put(tmp_path, body='cat > "%s/stdin"\n'):
    log = tmp_path / "kvlog"
    log.mkdir()
    fake = tmp_path / "fake-kv-put.sh"
    fake.write_text('#!/bin/sh\nprintf "%%s" "$*" > "%s/argv"\n' % (log, ) + (body % log))
    fake.chmod(0o755)
    return fake, log


def test_registry_push_secret_feeds_vault(tmp_path):
    fake, log = _fake_kv_put(tmp_path)
    res = subprocess.run(["make", "-C", str(K8S_DIR), "registry-push-secret", f"ENV_FILE={_push_env(tmp_path)}",
                          "KUBECTL=false", f"KV_PUT={fake}"], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert (log / "argv").read_text().strip() == "gitlab-runner/registry-push"
    assert json.loads((log / "stdin").read_text()) == {"username": "ci-push", "password": _PUSH_PW}
    assert _PUSH_PW not in (log / "argv").read_text()
    assert _PUSH_PW not in res.stdout and _PUSH_PW not in res.stderr


@pytest.mark.parametrize("missing", ["CI_REGISTRY_USER", "CI_REGISTRY_PASSWORD"])
def test_registry_push_secret_requires_vars(tmp_path, missing):
    fake, log = _fake_kv_put(tmp_path)
    env = _push_env(tmp_path, user=None if missing == "CI_REGISTRY_USER" else "ci-push",
                    pw=None if missing == "CI_REGISTRY_PASSWORD" else _PUSH_PW)
    res = subprocess.run(["make", "-C", str(K8S_DIR), "registry-push-secret", f"ENV_FILE={env}",
                          "KUBECTL=false", f"KV_PUT={fake}"], capture_output=True, text=True)
    assert res.returncode != 0
    assert missing in res.stderr
    assert not (log / "argv").exists()
    assert _PUSH_PW not in res.stderr


def test_registry_push_secret_fails_when_kv_put_fails(tmp_path):
    fake = tmp_path / "fail-kv-put.sh"
    fake.write_text('#!/bin/sh\ncat >/dev/null\necho "kv-put FAIL" >&2\nexit 1\n')
    fake.chmod(0o755)
    kubectl = tmp_path / "kubectl-spy"
    marker = tmp_path / "kubectl.calls"
    kubectl.write_text('#!/bin/sh\necho "$*" >> %s\nexit 0\n' % marker)
    kubectl.chmod(0o755)
    res = subprocess.run(["make", "-C", str(K8S_DIR), "registry-push-secret", f"ENV_FILE={_push_env(tmp_path)}",
                          f"KUBECTL={kubectl}", f"KV_PUT={fake}"], capture_output=True, text=True)
    assert res.returncode != 0
    assert "kv-put FAIL" in res.stderr
    assert not marker.exists(), marker.read_text()
    assert _PUSH_PW not in res.stderr


def test_registry_push_secret_ok_when_externalsecret_missing(tmp_path):
    fake, _ = _fake_kv_put(tmp_path)
    res = subprocess.run(["make", "-C", str(K8S_DIR), "registry-push-secret", f"ENV_FILE={_push_env(tmp_path)}",
                          "KUBECTL=false", f"KV_PUT={fake}"], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


@needs_helm
@pytest.mark.parametrize("which", ["build", "deploy"])
def test_pod_termination_grace_short(which):
    cfg = _k8s_cfg(which)
    for key in ("pod_termination_grace_period_seconds", "cleanup_grace_period_seconds"):
        assert key in cfg, key
        assert 0 <= cfg[key] <= 10, (key, cfg[key])


@pytest.mark.parametrize("which", ["build", "deploy"])
def test_runner_and_helper_images_pinned_same_version(which):
    vals = yaml.safe_load((CHART / f"values-{which}.yaml").read_text())
    assert vals["image"] == {"registry": "192.168.145.90:5000/registry.gitlab.com",
                             "repository": "gitlab-org/gitlab-runner", "tag": "alpine-v19.5.2"}
    assert ('helper_image = "192.168.145.90:5000/registry.gitlab.com/gitlab-org/gitlab-runner/'
            'gitlab-runner-helper:x86_64-v19.5.2"') in vals["runners"]["config"]


DATA_VALUES = K8S_DIR / "charts" / "data" / "values.yaml"


@needs_helm
def test_build_cache_s3_minio():
    cache = _runner_toml("build")["runners"][0]["cache"]
    assert cache["Type"] == "s3" and cache["Shared"] is True
    s3 = cache["s3"]
    assert s3["ServerAddress"] == "alpha-data-minio.data.svc.cluster.local:9000"
    assert s3["BucketName"] == "gitlab-runner-cache"
    assert s3["BucketLocation"] == "us-east-1"
    assert s3["AuthenticationType"] == "access-key"
    assert "AccessKey" not in s3 and "SecretKey" not in s3


@needs_helm
def test_build_mounts_cache_secret_deploy_does_not():
    (dep,) = [d for d in _render("build") if d["kind"] == "Deployment"]
    vols = {v["name"]: v for v in dep["spec"]["template"]["spec"]["volumes"]}
    secret_names = [v.get("secret", {}).get("secretName") for v in vols.values()]
    projected = [s.get("secret", {}).get("name") for v in vols.values()
                 for s in v.get("projected", {}).get("sources", [])]
    assert "runner-cache-s3" in secret_names + projected
    assert "runner-cache-s3" not in _render_text("deploy")
    assert "runners.cache" not in (CHART / "values-deploy.yaml").read_text()


def test_runner_cache_external_secrets():
    docs = {(d["metadata"]["namespace"], d["metadata"]["name"]): d
            for d in _docs(INFRA / "external-secrets" / "runner-cache.yaml")}
    assert set(docs) == {("gitlab-runner", "runner-cache-s3"), ("data", "minio-runner-cache")}
    for d in docs.values():
        assert d["kind"] == "ExternalSecret"
        assert d["spec"]["secretStoreRef"] == {"kind": "ClusterSecretStore", "name": "vault"}
        assert d["spec"]["target"]["creationPolicy"] == "Owner"
        assert {r["remoteRef"]["key"] for r in d["spec"]["data"]} == {"gitlab-runner/runner-cache"}
    runner = {r["secretKey"]: r["remoteRef"]["property"] for r in docs[("gitlab-runner", "runner-cache-s3")]["spec"]["data"]}
    assert runner == {"accesskey": "accesskey", "secretkey": "secretkey"}
    minio = {r["secretKey"]: r["remoteRef"]["property"] for r in docs[("data", "minio-runner-cache")]["spec"]["data"]}
    assert minio == {"secretkey": "secretkey"}


def test_minio_runner_cache_user_scoped_to_bucket():
    minio = yaml.safe_load(DATA_VALUES.read_text())["minio"]
    assert "gitlab-runner-cache" in [b["name"] for b in minio["buckets"]]
    (user,) = minio["users"]
    assert user == {"accessKey": "gitlab-runner-cache", "existingSecret": "minio-runner-cache",
                    "existingSecretKey": "secretkey", "policy": "gitlab-runner-cache"}
    (pol,) = [p for p in minio["policies"] if p["name"] == "gitlab-runner-cache"]
    resources = {r for s in pol["statements"] for r in s["resources"]}
    assert resources == {"arn:aws:s3:::gitlab-runner-cache", "arn:aws:s3:::gitlab-runner-cache/*"}
    actions = {a for s in pol["statements"] for a in s["actions"]}
    assert not any(a.startswith("admin:") or a in ("s3:*", "s3:CreateBucket", "s3:DeleteBucket") for a in actions)


def test_minio_netpol_allows_ci_jobs_on_api_port_only():
    (np,) = [d for d in _docs(INFRA / "network-policies" / "data.yaml") if d["metadata"]["name"] == "allow-minio"]
    for rule in np["spec"]["ingress"]:
        ns = [f.get("namespaceSelector", {}).get("matchLabels", {}).get("kubernetes.io/metadata.name") for f in rule["from"]]
        ports = [p["port"] for p in rule["ports"]]
        if "ci-jobs" in ns:
            assert ports == [9000]
            return
    pytest.fail("allow-minio không mở cho ns ci-jobs")


def test_runner_cache_secret_target_declared():
    mk = (K8S_DIR / "Makefile").read_text()
    assert ".PHONY: runner-cache-secret" in mk
    assert "external-secrets/runner-cache.yaml" in mk
    deploy = mk.split("\ndeploy-gitlab-runner:", 1)[1].split("\n\n", 1)[0]
    assert "externalsecret runner-cache-s3" in deploy
