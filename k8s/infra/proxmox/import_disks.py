#!/usr/bin/env python3
import argparse
import glob
import json
import os
import re
import subprocess
import sys

CONTROLLERS = ["ide", "sata", "scsi", "nvme"]
_KEY = re.compile(r'^(ide|sata|scsi|nvme)(\d+):(\d+)\.(\w+)\s*=\s*"(.*)"\s*$', re.IGNORECASE)
GIB = 1024 ** 3


def vmx_disks(vmx_text):
    devs = {}
    for line in vmx_text.splitlines():
        m = _KEY.match(line.strip())
        if m:
            ctl, bus, unit, attr, val = m.groups()
            devs.setdefault((CONTROLLERS.index(ctl.lower()), int(bus), int(unit)), {})[attr.lower()] = val
    out = []
    for _, d in sorted(devs.items()):
        if d.get("present", "").upper() != "TRUE" or d.get("devicetype", "").startswith("cdrom"):
            continue
        out.append(re.split(r"[\\/]", d["filename"])[-1])
    return out


_HINT = re.compile(r'^parentFileNameHint="(.*)"\s*$', re.M)


def local_parent_hint(hint, base_dir):
    if re.match(r"^[A-Za-z]:\\", hint):
        folder, name = hint.split("\\")[-2:]
        return os.path.join(base_dir, folder, name)
    return hint


def rewrite_descriptor(text, base_dir):
    return _HINT.sub(lambda m: 'parentFileNameHint="%s"' % local_parent_hint(m.group(1), base_dir), text)


def _field(text, key):
    m = re.search(r"^%s=(\w+)" % key, text, re.M)
    return m.group(1) if m else None


def check_cid(child_text, parent_text):
    if _field(child_text, "parentCID") != _field(parent_text, "CID"):
        raise ValueError("parentCID %s khác CID đĩa cha %s" % (_field(child_text, "parentCID"), _field(parent_text, "CID")))


def _descriptor(path):
    with open(path, "rb") as f:
        return f.read(65536).decode("latin-1")


def prepare_chain(disk, base_dir, dry):
    path = disk
    if not os.path.exists(path):
        raise ValueError("thiếu file đĩa %s — chép lại thư mục VM" % path)
    while True:
        text = _descriptor(path)
        m = _HINT.search(text)
        if not m:
            return
        new = rewrite_descriptor(text, base_dir)
        if new != text and not dry:
            if os.path.getsize(path) > 65536:
                raise ValueError("%s: descriptor nhúng, không sửa hint được" % path)
            if not os.path.exists(path + ".orig"):
                with open(path + ".orig", "w", encoding="latin-1") as f:
                    f.write(text)
            with open(path, "w", encoding="latin-1") as f:
                f.write(new)
        parent = os.path.join(os.path.dirname(path), local_parent_hint(m.group(1), base_dir))
        if not os.path.exists(parent):
            raise ValueError("thiếu đĩa cha %s (của %s) — chép thư mục mẫu vào %s" % (parent, path, base_dir))
        check_cid(text, _descriptor(parent))
        path = parent


def check_sizes(expected_gb, actual_bytes):
    actual_gb = [round(b / GIB) for b in actual_bytes]
    if actual_gb != list(expected_gb):
        raise ValueError("đĩa trong .vmx %s GB khác vms.conf %s GB" % (actual_gb, list(expected_gb)))


def _conf_row(conf, vmid):
    for line in open(conf):
        f = line.split("#", 1)[0].split()
        if f and f[0] == str(vmid):
            return [int(x) for x in f[6].split(",")]
    raise SystemExit("vmid %s không có trong %s" % (vmid, conf))


def _qm_config(vmid):
    out = subprocess.run(["qm", "config", str(vmid)], capture_output=True, text=True, check=True).stdout
    return dict(l.split(": ", 1) for l in out.splitlines() if ": " in l)


def _run(cmd, dry):
    print("+ " + " ".join(cmd))
    if not dry:
        subprocess.run(cmd, check=True)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("vmid", type=int)
    ap.add_argument("--root", default="/mnt/hdd/import")
    ap.add_argument("--storage", default="local-lvm")
    ap.add_argument("--conf", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "vms.conf"))
    ap.add_argument("--base", help="thư mục đĩa mẫu của linked clone (mặc định <root>/base)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    base = a.base or os.path.join(a.root, "base")

    vmxs = glob.glob(os.path.join(a.root, str(a.vmid), "**", "*.vmx"), recursive=True)
    if len(vmxs) != 1:
        raise SystemExit("cần đúng 1 file .vmx dưới %s/%s, thấy %d" % (a.root, a.vmid, len(vmxs)))
    folder = os.path.dirname(vmxs[0])
    disks = [os.path.join(folder, n) for n in vmx_disks(open(vmxs[0], errors="replace").read())]
    for d in disks:
        prepare_chain(d, base, a.dry_run)
        if not a.dry_run:
            subprocess.run(["qemu-img", "info", "--backing-chain", d], capture_output=True, check=True)
    sizes = [json.loads(subprocess.run(["qemu-img", "info", "--output", "json", d], capture_output=True, text=True,
                                       check=True).stdout)["virtual-size"] for d in disks]
    check_sizes(_conf_row(a.conf, a.vmid), sizes)
    if not a.dry_run and any(k.startswith(("scsi", "sata", "ide", "virtio")) and k[-1].isdigit()
                             for k in _qm_config(a.vmid)):
        raise SystemExit("VM %s đã có đĩa — không import chồng" % a.vmid)

    for i, disk in enumerate(disks):
        before = {k for k in (_qm_config(a.vmid) if not a.dry_run else {}) if k.startswith("unused")}
        _run(["qm", "disk", "import", str(a.vmid), disk, a.storage, "--format", "raw"], a.dry_run)
        if a.dry_run:
            vol = "<unused mới>"
        else:
            cfg = _qm_config(a.vmid)
            new = [k for k in cfg if k.startswith("unused") and k not in before]
            if len(new) != 1:
                raise SystemExit("không xác định được volume vừa import cho %s: %s" % (disk, new))
            vol = cfg[new[0]]
        _run(["qm", "set", str(a.vmid), "--scsi%d" % i, "%s,discard=on,iothread=1,ssd=1" % vol], a.dry_run)
    _run(["qm", "set", str(a.vmid), "--boot", "order=scsi0"], a.dry_run)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ValueError as e:
        sys.exit("import_disks: %s" % e)
