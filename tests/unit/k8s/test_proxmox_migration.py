import ipaddress
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PROXMOX = REPO_ROOT / "k8s/infra/proxmox"

SPEC_VMS = {
    "registry": (2, 2, [20, 40]),
    "loadbalancer": (1, 1, [20]),
    "rancher-server": (2, 4, [20, 20]),
    "k8s-master-1": (6, 12, [60]),
    "k8s-worker-1": (8, 20, [20, 100]),
    "k8s-worker-2": (8, 20, [20, 100]),
    "gitlab": (4, 12, [20, 60]),
    "data-master-1": (2, 3, [40, 40, 60]),
    "data-master-2": (2, 3, [40, 40, 60]),
    "data-master-3": (2, 3, [40, 40, 60]),
}


def _vms():
    out = []
    for line in (PROXMOX / "vms.conf").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        vmid, name, ip, cores, mem_mb, mac, disks = line.split()
        out.append({"vmid": int(vmid), "name": name, "ip": ip, "cores": int(cores), "mem_mb": int(mem_mb),
                    "mac": mac, "disks": [int(d) for d in disks.split(",")]})
    return out


def test_vms_conf_matches_spec():
    vms = _vms()
    assert len(vms) == 10
    assert {v["name"] for v in vms} == set(SPEC_VMS)
    lan = ipaddress.ip_network("192.168.145.0/24")
    for v in vms:
        assert ipaddress.ip_address(v["ip"]) in lan, v
        assert v["vmid"] == 100 + int(v["ip"].split(".")[-1]), v
        cores, mem_gb, disks = SPEC_VMS[v["name"]]
        assert (v["cores"], v["mem_mb"], v["disks"]) == (cores, mem_gb * 1024, disks), v
    assert sum(v["cores"] for v in vms) == 37
    assert sum(v["mem_mb"] for v in vms) == 80 * 1024


def test_vms_conf_macs():
    macs = [v["mac"] for v in _vms()]
    for m in macs:
        assert re.fullmatch(r"(00:0c:29|00:50:56):[0-9a-f]{2}(:[0-9a-f]{2}){2}", m), m
    assert len(set(macs)) == len(macs)


import importlib.util
import subprocess
import sys

import yaml

MAC = "00:0c:29:e6:ac:10"
NETPLAN = {"network": {"ethernets": {"ens33": {
    "addresses": ["192.168.145.95/24"], "gateway4": "192.168.145.2",
    "nameservers": {"addresses": ["8.8.8.8", "8.8.4.4"]}}}, "version": 2}}


def _netplan_pin():
    spec = importlib.util.spec_from_file_location("netplan_pin", PROXMOX / "netplan_pin.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_pin_interface_adds_match_and_set_name():
    out = _netplan_pin().pin_interface(NETPLAN, "ens33", MAC)
    eth = out["network"]["ethernets"]["ens33"]
    assert eth["match"] == {"macaddress": MAC}
    assert eth["set-name"] == "ens33"
    for k, v in NETPLAN["network"]["ethernets"]["ens33"].items():
        assert eth[k] == v
    assert "match" not in NETPLAN["network"]["ethernets"]["ens33"]


def test_pin_interface_overrides_existing_match():
    doc = yaml.safe_load(yaml.safe_dump(NETPLAN))
    doc["network"]["ethernets"]["ens33"]["match"] = {"name": "ens33"}
    eth = _netplan_pin().pin_interface(doc, "ens33", MAC)["network"]["ethernets"]["ens33"]
    assert eth["match"] == {"macaddress": MAC}


def _cli(tmp_path, *files):
    return subprocess.run([sys.executable, str(PROXMOX / "netplan_pin.py"), "ens33", MAC, *map(str, files)],
                          capture_output=True, text=True)


def test_cli_edits_only_file_with_iface(tmp_path):
    main, other = tmp_path / "00-installer-config.yaml", tmp_path / "01-other.yaml"
    main.write_text(yaml.safe_dump(NETPLAN))
    other_text = yaml.safe_dump({"network": {"version": 2, "bridges": {"br0": {"dhcp4": False}}}})
    other.write_text(other_text)
    res = _cli(tmp_path, main, other)
    assert res.returncode == 0, res.stderr
    assert yaml.safe_load(main.read_text())["network"]["ethernets"]["ens33"]["set-name"] == "ens33"
    assert (tmp_path / "00-installer-config.yaml.pre-proxmox").read_text() == yaml.safe_dump(NETPLAN)
    assert other.read_text() == other_text


def test_cli_refuses_two_files_with_iface(tmp_path):
    a, b = tmp_path / "00-a.yaml", tmp_path / "50-cloud-init.yaml"
    for f in (a, b):
        f.write_text(yaml.safe_dump(NETPLAN))
    res = _cli(tmp_path, a, b)
    assert res.returncode == 2 and res.stderr.startswith("netplan_pin: 2 file"), res.stderr
    assert yaml.safe_load(a.read_text()) == NETPLAN and yaml.safe_load(b.read_text()) == NETPLAN


def test_cli_refuses_no_file_with_iface(tmp_path):
    f = tmp_path / "01-other.yaml"
    f.write_text(yaml.safe_dump({"network": {"version": 2}}))
    res = _cli(tmp_path, f)
    assert res.returncode == 2 and res.stderr.startswith("netplan_pin: 0 file"), res.stderr


def test_prep_guest_never_applies_netplan():
    text = (PROXMOX / "prep-guest.sh").read_text()
    assert "netplan generate" in text
    assert not re.search(r"netplan\s+(apply|try)", text)
    assert subprocess.run(["bash", "-n", str(PROXMOX / "prep-guest.sh")]).returncode == 0


def test_vmbr1_snippet():
    text = (PROXMOX / "vmbr1.interfaces").read_text()
    assert "iface vmbr1 inet static" in text
    assert re.search(r"address\s+192\.168\.145\.2/24", text)
    assert re.search(r"bridge-ports\s+none", text)
    assert "ip_forward" in text
    assert re.search(r"post-up\s+iptables -t nat -A POSTROUTING -s 192\.168\.145\.0/24 -o vmbr0 -j MASQUERADE", text)
    assert re.search(r"post-down\s+iptables -t nat -D POSTROUTING -s 192\.168\.145\.0/24 -o vmbr0 -j MASQUERADE", text)


def _create_vms_dry_run(tmp_path, existing):
    log = tmp_path / "qm.log"
    fake = tmp_path / "qm"
    fake.write_text('#!/bin/bash\necho "$*" >> %s\n[ "$1" != status ] && exit 0\n'
                    'for e in %s; do [ "$2" = "$e" ] && exit 0; done\nexit 2\n' % (log, " ".join(existing)))
    fake.chmod(0o755)
    res = subprocess.run(["bash", str(PROXMOX / "create-vms.sh"), str(PROXMOX / "vms.conf")],
                         env={"QM": str(fake), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    return [l for l in log.read_text().splitlines() if l.startswith("create ")]


def test_create_vms_skips_existing(tmp_path):
    creates = _create_vms_dry_run(tmp_path, ["196"])
    assert len(creates) == 9
    assert not any(c.startswith("create 196 ") for c in creates)


def test_create_vms_flags(tmp_path):
    creates = {c.split()[1]: c for c in _create_vms_dry_run(tmp_path, [])}
    assert len(creates) == 10
    c = creates["195"]
    for flag in ["--name k8s-master-1", "--cores 6", "--memory 12288", "--balloon 12288", "--cpu host", "--machine q35",
                 "--bios seabios", "--scsihw virtio-scsi-single", "--net0 virtio=00:0c:29:e6:ac:10,bridge=vmbr1",
                 "--agent enabled=1", "--onboot 1", "--ostype l26"]:
        assert flag in c, (flag, c)
    assert not re.search(r"--(scsi|sata|ide|virtio)\d", c)
    for line in creates.values():
        mem = re.search(r"--memory (\d+)", line).group(1)
        assert re.search(r"--balloon %s( |$)" % mem, line), line
    order = {"200": 1, "201": 1, "202": 1, "190": 2, "193": 3, "195": 4, "196": 5, "197": 5, "194": 6, "198": 6}
    for vmid, n in order.items():
        assert re.search(r"--startup order=%d(,|$| )" % n, creates[vmid]), creates[vmid]
    for vmid in ("200", "201", "202", "190"):
        assert "up=60" in creates[vmid], creates[vmid]
    for vmid in ("193", "195", "196", "197", "194", "198"):
        assert "up=" not in creates[vmid], creates[vmid]


import pytest


def _import_disks():
    spec = importlib.util.spec_from_file_location("import_disks", PROXMOX / "import_disks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_vmx_disks_orders_numerically():
    vmx = ('scsi0:10.present = "TRUE"\nscsi0:10.fileName = "c.vmdk"\n'
           'scsi0:1.present = "TRUE"\nscsi0:1.fileName = "b.vmdk"\n'
           'scsi0:0.present = "TRUE"\nscsi0:0.fileName = "a.vmdk"\n')
    assert _import_disks().vmx_disks(vmx) == ["a.vmdk", "b.vmdk", "c.vmdk"]


def test_vmx_disks_skips_cdrom():
    vmx = ('scsi0:0.present = "TRUE"\nscsi0:0.fileName = "k8s-master-1.vmdk"\n'
           'sata0:1.present = "TRUE"\nsata0:1.deviceType = "cdrom-image"\n'
           'sata0:1.fileName = "C:\\ISO\\ubuntu-20.04.iso"\n'
           'sata0:0.present = "TRUE"\nsata0:0.deviceType = "cdrom-raw"\nsata0:0.fileName = "auto detect"\n')
    assert _import_disks().vmx_disks(vmx) == ["k8s-master-1.vmdk"]


def test_vmx_disks_controller_order():
    vmx = ('scsi0:0.present = "TRUE"\nscsi0:0.fileName = "scsi.vmdk"\n'
           'nvme0:0.present = "TRUE"\nnvme0:0.fileName = "nvme.vmdk"\n'
           'sata0:0.present = "TRUE"\nsata0:0.fileName = "sata.vmdk"\n'
           'ide0:0.present = "TRUE"\nide0:0.fileName = "ide.vmdk"\n')
    assert _import_disks().vmx_disks(vmx) == ["ide.vmdk", "sata.vmdk", "scsi.vmdk", "nvme.vmdk"]


def test_vmx_disks_keeps_delta_disk():
    vmx = 'scsi0:0.present = "TRUE"\nscsi0:0.fileName = "Ubuntu server-cl1-000001.vmdk"\n'
    assert _import_disks().vmx_disks(vmx) == ["Ubuntu server-cl1-000001.vmdk"]


CLONE_DESC = ('# Disk DescriptorFile\nversion=1\nencoding="windows-1252"\nCID=b31dc7cb\nparentCID=8471d6b8\n'
              'createType="twoGbMaxExtentSparse"\n'
              'parentFileNameHint="C:\\VMWare\\Ubuntu server\\Ubuntu server.vmdk"\n'
              '# Extent description\nRW 8323072 SPARSE "Ubuntu server-cl1-s001.vmdk"\n')


def test_local_parent_hint():
    m = _import_disks()
    assert m.local_parent_hint("C:\\VMWare\\Ubuntu server\\Ubuntu server.vmdk", "/mnt/stage/import/base") \
        == "/mnt/stage/import/base/Ubuntu server/Ubuntu server.vmdk"
    assert m.local_parent_hint("Ubuntu server-cl1.vmdk", "/b") == "Ubuntu server-cl1.vmdk"


def test_rewrite_descriptor_only_changes_hint():
    out = _import_disks().rewrite_descriptor(CLONE_DESC, "/b")
    assert 'parentFileNameHint="/b/Ubuntu server/Ubuntu server.vmdk"' in out
    assert out.replace('"/b/Ubuntu server/Ubuntu server.vmdk"', "X") == \
        CLONE_DESC.replace('"C:\\VMWare\\Ubuntu server\\Ubuntu server.vmdk"', "X")


def test_check_cid():
    m = _import_disks()
    m.check_cid(CLONE_DESC, "CID=8471d6b8\nparentCID=ffffffff\n")
    with pytest.raises(ValueError, match="CID"):
        m.check_cid(CLONE_DESC, "CID=deadbeef\nparentCID=ffffffff\n")


def test_prepare_chain_rejects_missing_parent(tmp_path):
    d = tmp_path / "196"
    d.mkdir()
    (d / "Ubuntu server-cl1.vmdk").write_text(CLONE_DESC)
    with pytest.raises(ValueError, match="thiếu đĩa cha"):
        _import_disks().prepare_chain(str(d / "Ubuntu server-cl1.vmdk"), str(tmp_path / "base"), dry=True)
    assert (d / "Ubuntu server-cl1.vmdk").read_text() == CLONE_DESC


def test_prepare_chain_rewrites_and_keeps_orig(tmp_path):
    base = tmp_path / "base" / "Ubuntu server"
    base.mkdir(parents=True)
    (base / "Ubuntu server.vmdk").write_text("# Disk DescriptorFile\nCID=8471d6b8\nparentCID=ffffffff\n")
    d = tmp_path / "196"
    d.mkdir()
    (d / "Ubuntu server-cl1.vmdk").write_text(CLONE_DESC)
    _import_disks().prepare_chain(str(d / "Ubuntu server-cl1.vmdk"), str(tmp_path / "base"), dry=False)
    assert str(base / "Ubuntu server.vmdk") in (d / "Ubuntu server-cl1.vmdk").read_text()
    assert (d / "Ubuntu server-cl1.vmdk.orig").read_text() == CLONE_DESC


def test_vmx_disks_ignores_not_present():
    vmx = ('scsi0:0.present = "TRUE"\nscsi0:0.fileName = "a.vmdk"\n'
           'scsi0:2.present = "FALSE"\nscsi0:2.fileName = "old.vmdk"\n')
    assert _import_disks().vmx_disks(vmx) == ["a.vmdk"]


def test_vmx_disks_absolute_windows_path_to_basename():
    vmx = 'scsi0:0.present = "TRUE"\nscsi0:0.fileName = "D:\\VMs\\gitlab\\gitlab-1.vmdk"\n'
    assert _import_disks().vmx_disks(vmx) == ["gitlab-1.vmdk"]


def test_check_sizes():
    m = _import_disks()
    gib = 1024 ** 3
    m.check_sizes([20, 40], [20 * gib, 40 * gib])
    with pytest.raises(ValueError):
        m.check_sizes([20, 40], [40 * gib, 20 * gib])
    with pytest.raises(ValueError):
        m.check_sizes([40, 40, 60], [40 * gib, 40 * gib])


BOOT_ORDER = ["200", "201", "202", "190", "193", "195", "196", "197", "194", "198"]


def test_import_all_order_and_gates():
    text = (PROXMOX / "import-all.sh").read_text()
    assert subprocess.run(["bash", "-n", str(PROXMOX / "import-all.sh")]).returncode == 0
    assert re.search(r"ORDER=\(%s\)" % " ".join(BOOT_ORDER), text)
    calls = [l for l in text.splitlines() if "import_disks.py" in l and not l.lstrip().startswith("#")]
    assert len(calls) == 2 and "--dry-run" in calls[0] and "--dry-run" not in calls[1], calls
    gates = [m.start() for m in re.finditer(r"^[ \t]*(start|wait_tcp)\b.*$", text, re.M)]
    lines = [text[g:text.index("\n", g)].split("#", 1)[0].split() for g in gates]
    seq = [(l[0], l[1:]) for l in lines]
    assert seq.index(("wait_tcp", ["192.168.145.103", "2049"])) < seq.index(("start", ["190"]))
    assert seq.index(("wait_tcp", ["192.168.145.95", "6443"])) < seq.index(("start", ["196", "197"]))


def test_prepare_chain_rejects_missing_disk(tmp_path):
    with pytest.raises(ValueError, match="thiếu file đĩa"):
        _import_disks().prepare_chain(str(tmp_path / "Ubuntu server-cl1.vmdk"), str(tmp_path / "base"), dry=True)
