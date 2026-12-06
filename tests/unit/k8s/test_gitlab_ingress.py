from pathlib import Path
import re
import shutil
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
GITLAB = K8S_DIR / "infra" / "ingress" / "gitlab.yaml"
_A = "nginx.ingress.kubernetes.io/"
GITLAB_IP = "192.168.145.98"
HOST = "gitlab.sunstack.org"


def _docs():
    return [d for d in yaml.safe_load_all(GITLAB.read_text()) if d]


def _one(kind):
    (d,) = [d for d in _docs() if d["kind"] == kind]
    return d


def _ingresses():
    ings = [d for d in _docs() if d["kind"] == "Ingress"]
    gated = [d for d in ings if _A + "auth-url" in (d["metadata"].get("annotations") or {})]
    open_ = [d for d in ings if _A + "auth-url" not in (d["metadata"].get("annotations") or {})]
    assert len(gated) == 1 and len(open_) == 1
    return gated[0], open_[0]


def _paths(ing):
    (rule,) = ing["spec"]["rules"]
    assert rule["host"] == HOST
    return rule["http"]["paths"]


def test_service_has_no_selector_and_matches_endpointslice():
    svc, eps = _one("Service"), _one("EndpointSlice")
    assert "selector" not in svc["spec"]
    assert svc["metadata"]["namespace"] == eps["metadata"]["namespace"] == "ingress-nginx"
    assert eps["metadata"]["labels"]["kubernetes.io/service-name"] == svc["metadata"]["name"]
    assert eps["metadata"]["labels"].get("endpointslice.kubernetes.io/managed-by") != "endpointslice-controller.k8s.io"
    assert eps["addressType"] == "IPv4"
    assert [a for e in eps["endpoints"] for a in e["addresses"]] == [GITLAB_IP]
    (svc_port,) = svc["spec"]["ports"]
    (ep_port,) = eps["ports"]
    assert ep_port["name"] == svc_port["name"] and ep_port["port"] == svc_port["targetPort"] == 80


def test_every_path_points_to_external_service_over_http():
    svc = _one("Service")
    for ing in _ingresses():
        assert ing["metadata"]["namespace"] == "ingress-nginx"
        assert ing["spec"]["ingressClassName"] == "nginx"
        a = ing["metadata"]["annotations"]
        assert a.get(_A + "backend-protocol", "HTTP") == "HTTP"
        assert a[_A + "proxy-body-size"] == "0"
        assert int(a[_A + "proxy-read-timeout"]) >= 3600
        assert int(a[_A + "proxy-send-timeout"]) >= 3600
        for p in _paths(ing):
            assert p["backend"]["service"]["name"] == svc["metadata"]["name"]
            assert p["backend"]["service"]["port"]["number"] == svc["spec"]["ports"][0]["port"]


def test_web_ui_asks_iam_gitlab_access():
    gated, _ = _ingresses()
    (path,) = _paths(gated)
    assert path["path"] == "/" and path["pathType"] == "Prefix"
    a = gated["metadata"]["annotations"]
    assert a[_A + "auth-url"] == "http://iam.portal.svc.cluster.local:8000/authz?action=gitlab:Access"
    assert a[_A + "auth-signin"] == "https://portal.sunstack.org/gate?rd=$scheme://$host$escaped_request_uri"
    assert a[_A + "auth-cache-key"] == "$http_cookie$host"
    assert a[_A + "auth-cache-duration"] == "200 202 30s"
    assert a[_A + "auth-response-headers"] == "X-Auth-Request-User,X-Auth-Request-Email"


def _open_regexes():
    _, open_ = _ingresses()
    assert open_["metadata"]["annotations"][_A + "use-regex"] == "true"
    paths = _paths(open_)
    assert all(p["pathType"] == "ImplementationSpecific" for p in paths)
    return [re.compile("^" + p["path"], re.IGNORECASE) for p in paths]


@pytest.mark.parametrize("uri", [
    "/group/project.git/info/refs?service=git-upload-pack",
    "/group/sub/project.git/git-upload-pack",
    "/group/project.git/git-receive-pack",
    "/group/project.git/info/lfs/objects/batch",
    "/api/v4/jobs/request",
    "/api/v4/projects?private_token=x",
])
def test_git_and_api_paths_bypass_iam(uri):
    assert any(r.match(uri) for r in _open_regexes()), uri


@pytest.mark.parametrize("uri", [
    "/",
    "/users/sign_in",
    "/group/project",
    "/group/project/-/blob/main/README.md",
    "/admin",
    "/api/graphql",
    "/-/profile",
])
def test_web_paths_stay_behind_iam(uri):
    assert not any(r.match(uri) for r in _open_regexes()), uri


def test_deploy_ingress_applies_gitlab():
    if not shutil.which("make"):
        pytest.skip("make binary not found")
    out = subprocess.run(
        ["make", "-n", "-C", str(K8S_DIR), "deploy-ingress", "UI_BASIC_AUTH_PASSWORD=x"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "ingress/gitlab.yaml" in out


def test_hosts_points_gitlab_to_lb():
    lines = [l.split() for l in (K8S_DIR / "hosts").read_text().splitlines() if l and not l.startswith("#")]
    assert ["192.168.145.93", HOST] in lines
