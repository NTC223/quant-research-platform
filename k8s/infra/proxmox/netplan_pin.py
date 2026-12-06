#!/usr/bin/env python3
import copy
import os
import sys

import yaml


def pin_interface(doc, iface, mac):
    out = copy.deepcopy(doc)
    eth = out["network"]["ethernets"][iface]
    eth["match"] = {"macaddress": mac}
    eth["set-name"] = iface
    return out


def _has_iface(doc, iface):
    return iface in (((doc or {}).get("network") or {}).get("ethernets") or {})


def main(argv):
    iface, mac, files = argv[0], argv[1].lower(), argv[2:]
    docs = {f: yaml.safe_load(open(f).read()) for f in files}
    hits = [f for f, d in docs.items() if _has_iface(d, iface)]
    if len(hits) != 1:
        print("netplan_pin: %d file khai %s (%s) — cần đúng 1, không sửa gì" % (len(hits), iface, " ".join(hits)),
              file=sys.stderr)
        return 2
    f = hits[0]
    backup = f + ".pre-proxmox"
    if not os.path.exists(backup):
        with open(backup, "w") as b:
            b.write(open(f).read())
        os.chmod(backup, os.stat(f).st_mode & 0o777)
    with open(f, "w") as out:
        yaml.safe_dump(pin_interface(docs[f], iface, mac), out, sort_keys=False, default_flow_style=False)
    print("netplan_pin: %s -> %s match %s" % (f, iface, mac))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
