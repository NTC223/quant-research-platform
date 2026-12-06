import os
from pathlib import Path
import subprocess

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "k8s/infra/teleport/set-node.sh"

NO_LABELS = """version: v3
teleport:
  nodename: k8s-master-2
  data_dir: /var/lib/teleport
auth_service:
  enabled: "no"
ssh_service:
  enabled: "yes"
  commands:
  - name: hostname
    command: [hostname]
proxy_service:
  enabled: "no"
"""
WITH_LABELS = """version: v3
teleport:
  data_dir: /var/lib/teleport
ssh_service:
  enabled: "yes"
  labels:
    nameserver: loadbalancer
    group: old
  commands:
  - name: hostname
    command: [hostname]
"""


def run(tmp_path, content, *args, teleport_exit=0):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "teleport"
    fake.write_text(f"#!/bin/sh\nexit {teleport_exit}\n")
    fake.chmod(0o755)
    conf = tmp_path / "teleport.yaml"
    if not conf.exists():
        conf.write_text(content)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "TELEPORT_YAML": str(conf)}
    result = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True)
    return result, conf


def test_script_is_valid_bash():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)


def test_adds_labels_when_block_missing(tmp_path):
    result, conf = run(tmp_path, NO_LABELS, "k8s-worker-1", "group=k8s")
    assert result.returncode == 0, result.stderr
    text = conf.read_text()
    assert "  nodename: k8s-worker-1\n" in text and "k8s-master-2" not in text
    assert "ssh_service:\n  labels:\n    group: k8s\n" in text


def test_keeps_other_labels_and_inserts_missing_nodename(tmp_path):
    result, conf = run(tmp_path, WITH_LABELS, "loadbalancer", "group=infra")
    assert result.returncode == 0, result.stderr
    text = conf.read_text()
    assert "teleport:\n  nodename: loadbalancer\n" in text
    assert "    nameserver: loadbalancer\n" in text
    assert "    group: infra\n" in text and "group: old" not in text


def test_rerun_changes_nothing_and_keeps_first_backup(tmp_path):
    run(tmp_path, NO_LABELS, "k8s-worker-1", "group=k8s")
    conf = tmp_path / "teleport.yaml"
    once = conf.read_text()
    run(tmp_path, NO_LABELS, "k8s-worker-1", "group=k8s")
    assert conf.read_text() == once
    assert (tmp_path / "teleport.yaml.bak-rename").read_text() == NO_LABELS


def test_invalid_config_leaves_real_file_untouched(tmp_path):
    result, conf = run(tmp_path, NO_LABELS, "k8s-worker-1", "group=k8s", teleport_exit=1)
    assert result.returncode != 0
    assert conf.read_text() == NO_LABELS

