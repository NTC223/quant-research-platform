import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "k8s"
MAKEFILE = K8S_DIR / "Makefile"

OLD = "192.168.145.90:5000"
NEW = "192.168.145.90:5001"

PUSH_TARGETS = [
    "docker-push-portal", "docker-push-airflow", "docker-push-airflow-k8s", "docker-push-spark",
    "docker-push-spark-k8s", "docker-push-hive-metastore", "docker-push-dbt", "docker-push-platform",
    "mirror-ci-images", "mirror-backup-images",
]
ENV = {"PATH": "/usr/bin:/bin:/usr/local/bin", "TAG": "t1", "AIRFLOW_TAG": "t2", "LOCAL_TAG": "t3"}


def _dry(target):
    r = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target, "DOCKER=docker"],
                       capture_output=True, text=True, env=ENV)
    assert r.returncode == 0, r.stderr
    return r.stdout.replace("${REGISTRY_PUSH}", NEW).replace("${REGISTRY}", OLD)


def _push_lines(out):
    return [l.strip() for l in out.splitlines() if re.search(r"\bdocker push\b", l)]


@pytest.mark.parametrize("target", PUSH_TARGETS)
def test_no_push_via_5000(target):
    lines = _push_lines(_dry(target))
    assert lines, f"{target} không có dòng push"
    assert not [l for l in lines if f"push {OLD}/" in l]


@pytest.mark.parametrize("target", PUSH_TARGETS)
def test_push_via_5001(target):
    lines = _push_lines(_dry(target))
    assert all(re.search(rf"push {re.escape(NEW)}/\S+", l) for l in lines), lines


def test_push_path_same_as_tag_source():
    out = _dry("docker-push-platform")
    for name in ("api", "web", "worker"):
        assert f"docker tag {OLD}/alpha-platform/{name}:t1 {NEW}/alpha-platform/{name}:t1" in out
        assert f"docker push {NEW}/alpha-platform/{name}:t1" in out


def test_pull_tag_push_keeps_local_name_5000():
    out = _dry("mirror-backup-images")
    assert re.search(rf"docker tag \S+ {re.escape(OLD)}/\S+", out)
    assert re.search(rf"docker tag \S+ {re.escape(NEW)}/\S+", out)


def test_makefile_has_no_push_to_registry_var():
    text = MAKEFILE.read_text()
    assert "$(DOCKER) push $(REGISTRY)/" not in text
    assert "$(DOCKER) push $${REGISTRY}/" not in text


def test_registry_still_5000():
    text = MAKEFILE.read_text()
    assert re.search(rf"^REGISTRY\s+\?= {re.escape(OLD)}$", text, re.M)
    assert re.search(rf"^REGISTRY_PUSH\s+\?= {re.escape(NEW)}$", text, re.M)
    assert re.search(r"^export REGISTRY_PUSH$", text, re.M)


def test_kaniko_digest_check_matches_5001_repo_only():
    out = _dry("mirror-ci-images")
    assert f"{NEW}/gcr.io/kaniko-project/executor@sha256:0acd73a8" in out
    inspect = [l for l in out.splitlines() if "docker inspect" in l]
    assert inspect and all(OLD not in l for l in inspect)


def _dry_vars(target, *extra):
    r = subprocess.run(["make", "-n", "-C", str(K8S_DIR), target, "DOCKER=docker", *extra],
                       capture_output=True, text=True, env=ENV)
    assert r.returncode == 0, r.stderr
    return r.stdout.replace("${REGISTRY_PUSH}", NEW).replace("${REGISTRY}", OLD)


CRANE_UP = "sha256:dfb14543fc9d2b6231e50af38bb6631f60b21e5f93489c18b1f92f1f23e712b1"


def test_ci_mirror_pulls_git_python_crane():
    out = _dry("mirror-ci-images")
    assert "docker pull python:3.11-slim" in out
    assert f"docker pull gcr.io/go-containerregistry/crane@{CRANE_UP}" in out


def test_ci_mirror_pushes_via_5001():
    out = _dry("mirror-ci-images")
    for img in ("docker.io/library/python:3.11-slim",
                "gcr.io/go-containerregistry/crane:debug"):
        assert f"docker push {NEW}/{img}" in out, img
    assert f"docker push {OLD}/" not in out


def test_crane_local_digest_check_matches_5001_repo_when_set():
    local = "sha256:" + "ab" * 32
    out = _dry_vars("mirror-ci-images", f"CRANE_LOCAL_DIGEST={local}")
    assert f"{NEW}/gcr.io/go-containerregistry/crane@{local}" in out
    out_empty = _dry("mirror-ci-images")
    assert "CRANE_LOCAL_DIGEST" in out_empty


SP2_IMAGES = (
    ("semgrep/semgrep:1.182.1", "docker.io/semgrep/semgrep:1.182.1"),
    ("zricethezav/gitleaks:v8.30.1", "docker.io/zricethezav/gitleaks:v8.30.1"),
    ("aquasec/trivy:0.76.1", "docker.io/aquasec/trivy:0.76.1"),
    ("node:20-alpine", "docker.io/library/node:20-alpine"),
)


def test_ci_mirror_pulls_sp2_scan_test_images():
    out = _dry("mirror-ci-images")
    for src, _ in SP2_IMAGES:
        assert f"docker pull {src}" in out, src


def test_ci_mirror_pushes_sp2_images_via_5001():
    out = _dry("mirror-ci-images")
    for _, dst in SP2_IMAGES:
        assert f"docker push {NEW}/{dst}" in out, dst
