#!/usr/bin/env python3
import os
import random
import re
import socket
import subprocess
import time
import xml.etree.ElementTree as ET

OUT = "/var/lib/prometheus/node-exporter/gluster.prom"
VIP = "192.168.145.103"
lines, ok = [], True


def run(cmd, timeout=40):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


def metric(name, value, **labels):
    lab = ",".join(f'{k}="{v}"' for k, v in labels.items())
    lines.append(f"{name}{{{lab}}} {value}" if lab else f"{name} {value}")


r = run(["gluster", "volume", "list"])
vols = r.stdout.split() if r and r.returncode == 0 else []
ok &= bool(vols)
for vol in vols:
    for _ in range(3):
        st = run(["gluster", "volume", "status", vol, "--xml"])
        if st and st.returncode == 0 and "<opRet>0</opRet>" in st.stdout:
            break
        time.sleep(random.uniform(2, 6))
    else:
        ok = False
        continue
    for node in ET.fromstring(st.stdout).iter("node"):
        path = node.findtext("path") or ""
        if path.startswith("/"):
            metric("gluster_brick_online", 1 if node.findtext("status") == "1" else 0,
                   volume=vol, brick=f'{node.findtext("hostname")}:{path}')
    h = run(["gluster", "volume", "heal", vol, "info", "summary"])
    if not h or h.returncode != 0:
        ok = False
        continue
    pend = [int(x) for x in re.findall(r"Number of entries in heal pending: (\d+)", h.stdout)]
    split = [int(x) for x in re.findall(r"Number of entries in split-brain: (\d+)", h.stdout)]
    metric("gluster_heal_pending_entries", max(pend, default=0), volume=vol)
    metric("gluster_split_brain_entries", max(split, default=0), volume=vol)

g = run(["pidof", "ganesha.nfsd"], timeout=5)
try:
    socket.create_connection(("127.0.0.1", 2049), timeout=3).close()
    port_ok = True
except OSError:
    port_ok = False
metric("ganesha_up", 1 if g and g.returncode == 0 and port_ok else 0)
a = run(["ip", "-4", "-o", "addr", "show"], timeout=5)
metric("nfs_vip_holder", 1 if a and f" {VIP}/" in a.stdout else 0, vip=VIP)
if ok:
    metric("gluster_collector_last_success_timestamp_seconds", int(time.time()))

tmp = OUT + ".tmp"
with open(tmp, "w") as f:
    f.write("\n".join(lines) + "\n")
os.replace(tmp, OUT)
