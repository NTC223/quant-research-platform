#!/usr/bin/env python3
import json
import os
import socket
import subprocess
import sys
import time

LVS = ["lvs", "--noheadings", "--nosuffix", "--units", "b", "--separator", "|",
       "-o", "lv_name,vg_name,lv_size,lv_attr,pool_lv,data_percent,metadata_percent"]


def render(lvs_output, now):
    pools, provisioned = {}, {}
    for line in lvs_output.splitlines():
        f = [x.strip() for x in line.strip().split("|")]
        if len(f) != 7:
            continue
        name, vg, size, attr, pool_lv, data, meta = f
        key = "%s/%s" % (vg, name)
        if attr.startswith("t"):
            pools[key] = (int(size), float(data or 0), float(meta or 0))
        elif attr.startswith("V") and pool_lv:
            pk = "%s/%s" % (vg, pool_lv)
            provisioned[pk] = provisioned.get(pk, 0) + int(size)
    if not pools:
        raise ValueError("không thấy thin pool nào trong đầu ra lvs")
    out = []
    for metric, idx, help_ in [("pve_thinpool_data_percent", 1, "Phan tram du lieu thin pool da dung"),
                               ("pve_thinpool_metadata_percent", 2, "Phan tram metadata thin pool da dung"),
                               ("pve_thinpool_size_bytes", 0, "Kich thuoc thin pool (byte)")]:
        out += ["# HELP %s %s" % (metric, help_), "# TYPE %s gauge" % metric]
        for pool, vals in sorted(pools.items()):
            out.append('%s{pool="%s"} %s' % (metric, pool, vals[idx]))
    out += ["# HELP pve_thinpool_provisioned_bytes Tong co khai bao cua cac thin volume trong pool (cap thua neu lon hon size)",
            "# TYPE pve_thinpool_provisioned_bytes gauge"]
    for pool in sorted(pools):
        out.append('pve_thinpool_provisioned_bytes{pool="%s"} %d' % (pool, provisioned.get(pool, 0)))
    out += ["# HELP pve_collector_last_success_timestamp_seconds Lan ghi so lieu thanh cong gan nhat",
            "# TYPE pve_collector_last_success_timestamp_seconds gauge",
            "pve_collector_last_success_timestamp_seconds %d" % now]
    return "\n".join(out) + "\n"


UNSUPPORTED = 2 ** 64 - 1
QMP_DIR = "/var/run/qemu-server"
CONF_DIR = "/etc/pve/qemu-server"
VM_METRICS = [("pve_vm_memory_total_bytes", "stat-total-memory", "RAM tong cong trong VM (MemTotal)"),
              ("pve_vm_memory_available_bytes", "stat-available-memory", "RAM con dung duoc trong VM (MemAvailable, da loai cache)"),
              ("pve_vm_memory_free_bytes", "stat-free-memory", "RAM trong hoan toan trong VM (MemFree)"),
              ("pve_vm_memory_cache_bytes", "stat-disk-caches", "Bo nho dem dia trong VM (page cache)")]


def parse_guest_stats(reply):
    r = reply.get("return") or {}
    if not r.get("stats") or r.get("last-update", -1) <= 0:
        return None
    return r["stats"], r["last-update"]


def render_vms(vms):
    out = []
    for metric, key, help_ in VM_METRICS:
        out += ["# HELP %s %s" % (metric, help_), "# TYPE %s gauge" % metric]
        for vm in vms:
            v = vm["stats"].get(key)
            if v is not None and v != UNSUPPORTED:
                out.append('%s{vmid="%d",name="%s"} %d' % (metric, vm["vmid"], vm["name"], v))
    out += ["# HELP pve_vm_balloon_last_update_timestamp_seconds Lan balloon cua VM bao so lieu gan nhat",
            "# TYPE pve_vm_balloon_last_update_timestamp_seconds gauge"]
    for vm in vms:
        out.append('pve_vm_balloon_last_update_timestamp_seconds{vmid="%d",name="%s"} %d' % (vm["vmid"], vm["name"], vm["last_update"]))
    out += ["# HELP pve_vm_stats_vms So VM doc duoc so lieu RAM trong lan chay nay", "# TYPE pve_vm_stats_vms gauge",
            "pve_vm_stats_vms %d" % len(vms)]
    return "\n".join(out) + "\n"


def _vm_name(vmid):
    try:
        for line in open("%s/%d.conf" % (CONF_DIR, vmid)):
            if line.startswith("name:"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "vm%d" % vmid


def _qmp_guest_stats(vmid):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(3)
    try:
        s.connect("%s/%d.qmp" % (QMP_DIR, vmid))
        f = s.makefile("rw")
        f.readline()

        def cmd(o):
            f.write(json.dumps(o) + "\n")
            f.flush()
            while True:
                r = json.loads(f.readline())
                if "return" in r or "error" in r:
                    return r
        cmd({"execute": "qmp_capabilities"})
        return cmd({"execute": "qom-get", "arguments": {"path": "/machine/peripheral/balloon0", "property": "guest-stats"}})
    finally:
        s.close()


def collect_vms():
    vms = []
    for fn in sorted(os.listdir(QMP_DIR)):
        if not fn.endswith(".qmp"):
            continue
        vmid = int(fn[:-4])
        try:
            parsed = parse_guest_stats(_qmp_guest_stats(vmid))
        except (OSError, ValueError, KeyError) as e:
            print("pve_textfile_exporter: vm%d: %s" % (vmid, e), file=sys.stderr)
            continue
        if parsed:
            vms.append({"vmid": vmid, "name": _vm_name(vmid), "stats": parsed[0], "last_update": parsed[1]})
    return vms


def main(argv):
    directory = argv[0] if argv else "/var/lib/prometheus/node-exporter"
    text = render(subprocess.run(LVS, capture_output=True, text=True, check=True).stdout, int(time.time()))
    text += render_vms(collect_vms())
    tmp = os.path.join(directory, ".pve.prom.tmp")
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, os.path.join(directory, "pve.prom"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
