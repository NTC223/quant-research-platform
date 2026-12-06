from pathlib import Path
import subprocess

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "k8s/infra/proxmox/prep-worker.sh"


def test_prep_script_is_valid_bash():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)


def test_prep_script_pins_cluster_versions():
    text = SCRIPT.read_text()
    assert "core:/stable:/v1.30/" in text
    assert "1.30.14-" in text and "containerd.io=1.7.27-" in text


def test_prep_script_does_not_install_tailscale():
    text = SCRIPT.read_text()
    assert "tailscale.com/install.sh" not in text
    assert "tailscale up" not in text


def test_prep_script_matches_node_setup():
    text = SCRIPT.read_text()
    assert "SystemdCgroup = true" in text
    assert "registry-ca.crt" in text and "update-ca-certificates" in text
    assert "192.168.145.93 gitlab.sunstack.org" in text
    for name in ("emSign_ECC_Root_CA_-_C3", "emSign_ECC_Root_CA_-_G3", "emSign_Root_CA_-_C1", "emSign_Root_CA_-_G1",
                 "Comodo_AAA_Services_root"):
        assert name in text, name

