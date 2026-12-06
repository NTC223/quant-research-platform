import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
RUN_SH = REPO_ROOT / "loadtest/scripts/run.sh"

STUB = r"""#!/bin/bash
echo "$*" >> "$KLOG"
case "$*" in *" -f -"*) cat >/dev/null ;; esac
case "$*" in
  *"exec postgres-0"*"research.alpha "*"auth.users "*) echo "${STUB_ALPHAS-0}" ;;
  *"job-name="*"metadata.name"*) echo k6-pod ;;
  *"state.waiting.reason"*) echo "" ;;
  *"status.phase"*) echo Running ;;
  *"get job"*"succeeded"*) echo "/" ;;
  *"get secret"*) echo "${STUB_SECRET-eA==}" ;;
esac
exit 0
"""


def _env(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "kubectl").write_text(STUB)
    (bindir / "kubectl").chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "KLOG": str(tmp_path / "klog"),
        "LOADTEST_RESULTS_DIR": str(tmp_path / "results"),
        "LOADTEST_PASSWORD": "x",
    }


def _klog(tmp_path):
    p = tmp_path / "klog"
    return p.read_text() if p.exists() else ""


@pytest.mark.parametrize(
    "args,env_drop",
    [
        (["smoke", "service"], "LOADTEST_PASSWORD"),
        (["coldstart", "service"], None),
        (["coldstart", "pod", "--confirm-rollout"], None),
        (["ceiling", "nowhere"], None),
        (["e2e", "pod"], None),
        (["e2e", "ingress"], None),
    ],
)
def test_gates_exit_2_before_any_kubectl(tmp_path, args, env_drop):
    env = _env(tmp_path)
    if env_drop:
        env.pop(env_drop)
    r = subprocess.run(["bash", str(RUN_SH), *args], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 2
    assert _klog(tmp_path) == ""
    assert not (tmp_path / "results").exists()


def test_interrupt_deletes_running_job(tmp_path):
    env = _env(tmp_path)
    p = subprocess.Popen(["bash", str(RUN_SH), "smoke", "service"], env=env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 20
    while time.time() < deadline and "get job k6-smoke-service-" not in _klog(tmp_path):
        time.sleep(0.2)
    assert "get job k6-smoke-service-" in _klog(tmp_path), "run.sh không tới được vòng chờ Job"
    os.killpg(p.pid, signal.SIGINT)
    p.wait(timeout=20)
    deletes = [l for l in _klog(tmp_path).splitlines() if l.startswith("-n loadtest delete job k6-smoke-service-")]
    assert deletes, "Ctrl-C không xoá Job k6 -- tải vẫn bắn vào API"


@pytest.mark.parametrize("users", ["abc", "0", "1000"])
def test_users_gate_exit_2_before_any_kubectl(tmp_path, users):
    env = _env(tmp_path) | {"USERS": users}
    r = subprocess.run(["bash", str(RUN_SH), "smoke", "service"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 2
    assert _klog(tmp_path) == ""


def test_empty_client_secret_stops_before_creating_anything(tmp_path):
    env = _env(tmp_path) | {"STUB_SECRET": ""}
    r = subprocess.run(["bash", str(RUN_SH), "smoke", "service"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 1
    assert "client" in r.stderr.lower()
    assert " apply " not in f" {_klog(tmp_path)} "


def test_e2e_service_is_accepted_and_reaches_the_job_wait(tmp_path):
    env = _env(tmp_path) | {"STUB_ALPHAS": "0"}
    p = subprocess.Popen(["bash", str(RUN_SH), "e2e", "service"], env=env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    deadline = time.time() + 20
    while time.time() < deadline and "get job k6-smoke-service-" not in _klog(tmp_path) and p.poll() is None:
        time.sleep(0.2)
    alive = p.poll() is None
    if alive:
        os.killpg(p.pid, signal.SIGINT)
        p.wait(timeout=20)
    assert alive, f"run.sh e2e service thoát sớm: {p.stderr.read()}"
    klog = _klog(tmp_path)
    assert "get job k6-smoke-service-" in klog
    assert "e2e_simulate.js" in klog


def test_e2e_precheck_counts_loadtest_alphas_with_both_user_conditions(tmp_path):
    env = _env(tmp_path) | {"STUB_ALPHAS": "3"}
    r = subprocess.run(["bash", str(RUN_SH), "e2e", "service"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 1
    assert "alpha" in r.stderr.lower()
    klog = _klog(tmp_path)
    q = [l for l in klog.splitlines() if "exec postgres-0" in l and "research.alpha " in l]
    assert q, "tiền kiểm không hỏi Postgres"
    assert "username ~ '^loadtest-[0-9]{3}" in q[0] and "email like '%@loadtest.local'" in q[0]
    assert "join auth.users u" in q[0] and "research.users" not in q[0]
    assert " apply " not in f" {klog} "


def test_e2e_precheck_unreadable_count_stops(tmp_path):
    env = _env(tmp_path) | {"STUB_ALPHAS": ""}
    r = subprocess.run(["bash", str(RUN_SH), "e2e", "service"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 1
    assert " apply " not in f" {_klog(tmp_path)} "


@pytest.mark.parametrize("levels,users", [("3,1", "10"), ("1,1", "10"), ("1,3,6,10", "6"), ("0,3", "10")])
def test_e2e_levels_gate_exit_2_before_any_kubectl(tmp_path, levels, users):
    env = _env(tmp_path) | {"E2E_LEVELS": levels, "USERS": users}
    r = subprocess.run(["bash", str(RUN_SH), "e2e", "service"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 2
    assert _klog(tmp_path) == ""


def test_e2e_defaults_users_to_max_level(tmp_path):
    env = _env(tmp_path) | {"STUB_ALPHAS": "0", "E2E_LEVELS": "1,4"}
    env.pop("USERS", None)
    p = subprocess.Popen(["bash", str(RUN_SH), "e2e", "service"], env=env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 20
    while time.time() < deadline and p.poll() is None and not list((tmp_path / "results").glob("*-e2e-service-u*")):
        time.sleep(0.2)
    dirs = [d.name for d in (tmp_path / "results").glob("*-e2e-service-u*")] if (tmp_path / "results").exists() else []
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGINT)
        p.wait(timeout=20)
    assert dirs and all(d.endswith("-u4") for d in dirs), dirs


def test_e2e_explicit_users_wins(tmp_path):
    env = _env(tmp_path) | {"STUB_ALPHAS": "0", "E2E_LEVELS": "1,4", "USERS": "7"}
    p = subprocess.Popen(["bash", str(RUN_SH), "e2e", "service"], env=env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 20
    while time.time() < deadline and p.poll() is None and not list((tmp_path / "results").glob("*-e2e-service-u*")):
        time.sleep(0.2)
    dirs = [d.name for d in (tmp_path / "results").glob("*-e2e-service-u*")] if (tmp_path / "results").exists() else []
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGINT)
        p.wait(timeout=20)
    assert dirs and all(d.endswith("-u7") for d in dirs), dirs
