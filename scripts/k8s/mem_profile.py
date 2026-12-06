from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time

TARGET_NAMESPACES = {
    "data",
    "airflow",
    "platform",
    "auth",
    "vault",
    "external-secrets",
}

JVM = {
    ("data", "alpha-data-trino-coordinator", "trino-coordinator"),
    ("data", "my-cluster-my-cluster-dev", "kafka"),
    ("data", "hive-metastore", "hive-metastore"),
    ("auth", "alpha-auth-keycloak", "keycloak"),
    ("data", "spark-master", "spark-master"),
    ("data", "spark-worker", "spark-worker"),
    ("data", "spark-thriftserver", "spark-thriftserver"),
}


@dataclass(frozen=True)
class Rec:
    mem_request_mi: int
    mem_limit_mi: int
    heap_mi: int | None
    cpu_request_m: int


def roundup32(x: float) -> int:
    return math.ceil(x / 32) * 32


def floor64(x: float) -> int:
    return math.floor(x / 64) * 64


def workload_of(pod: str) -> str:
    m = re.match(r"^(.*)-[0-9a-z]{8,10}-[0-9a-z]{5}$", pod)
    if m:
        return m.group(1)
    m = re.match(r"^(.*)-\d+$", pod)
    if m:
        return m.group(1)
    return pod


def is_sidecar(container: str) -> bool:
    return container.endswith("-log-groomer") or container == "auto-unseal"


def recommend(
    p50_idle_mi: float,
    peak_batch_mi: float,
    p50_idle_cpu_m: float,
    *,
    jvm: bool,
    sidecar: bool,
    floor_limit_mi: int = 0,
) -> Rec:
    req_mi = roundup32(max(p50_idle_mi * 1.2, 64.0))
    formula_lim_mi = roundup32(max(peak_batch_mi * 1.5, float(req_mi * 2)))
    lim_mi = max(formula_lim_mi, roundup32(float(floor_limit_mi)))

    heap_mi = floor64(0.70 * formula_lim_mi) if jvm else None

    floor_cpu = 10 if sidecar else 50
    cpu_m = max(math.ceil(p50_idle_cpu_m * 1.5), floor_cpu)

    return Rec(
        mem_request_mi=req_mi,
        mem_limit_mi=lim_mi,
        heap_mi=heap_mi,
        cpu_request_m=cpu_m,
    )


def parse_summary(summary: dict, ts: str) -> list[tuple[str, str, str, str, int, int]]:
    rows = []
    pods = summary.get("pods", [])
    for pod in pods:
        pod_ref = pod.get("podRef", {})
        ns = pod_ref.get("namespace")
        pod_name = pod_ref.get("name")
        if not ns or not pod_name:
            continue

        for container in pod.get("containers", []):
            c_name = container.get("name")
            mem_block = container.get("memory")
            cpu_block = container.get("cpu")

            if not c_name or not mem_block or not cpu_block:
                continue

            ws_bytes = mem_block.get("workingSetBytes")
            cpu_nano = cpu_block.get("usageNanoCores")
            if ws_bytes is None or cpu_nano is None:
                continue

            rows.append((ts, str(ns), str(pod_name), str(c_name), int(ws_bytes), int(cpu_nano)))

    return rows


def sample_cmd(out: str, interval: int, minutes: int) -> int:
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    header = "ts,namespace,pod,container,working_set_bytes,cpu_nano_cores\n"
    if not out_path.exists():
        out_path.write_text(header)

    end_time = time.time() + (minutes * 60)

    res = subprocess.run(["kubectl", "get", "nodes", "-o", "name"], check=True, capture_output=True, text=True)
    nodes = [line.strip().replace("node/", "") for line in res.stdout.splitlines() if line.strip()]

    with open(out_path, "a", newline="") as f:
        writer = csv.writer(f)
        while time.time() < end_time:
            now_str = datetime.now(timezone.utc).isoformat()
            for node in nodes:
                try:
                    summary_res = subprocess.run(
                        ["kubectl", "get", "--raw", f"/api/v1/nodes/{node}/proxy/stats/summary"],
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                    summary = json.loads(summary_res.stdout)
                    rows = parse_summary(summary, now_str)
                    writer.writerows(rows)
                    f.flush()
                except Exception as e:
                    sys.stderr.write(f"Warning: Failed to fetch summary from {node}: {e}\n")

            time.sleep(interval)

    return 0


def load_metrics(csv_path: str) -> dict[tuple[str, str, str], dict[str, list[float]]]:
    data: dict[tuple[str, str, str], dict[str, list[float]]] = {}
    with open(csv_path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ns = row["namespace"]
            if ns not in TARGET_NAMESPACES:
                continue

            pod = row["pod"]
            workload = workload_of(pod)
            container = row["container"]
            key = (ns, workload, container)

            ws_bytes = float(row["working_set_bytes"])
            cpu_nano = float(row["cpu_nano_cores"])
            mem_mi = ws_bytes / 1048576.0
            cpu_m = cpu_nano / 1_000_000.0

            if key not in data:
                data[key] = {"mem": [], "cpu": []}
            data[key]["mem"].append(mem_mi)
            data[key]["cpu"].append(cpu_m)

    return data


def recommend_cmd(idle_csv: str, batch_csv: str, out: str) -> int:
    idle_data = load_metrics(idle_csv)
    batch_data = load_metrics(batch_csv)

    all_keys = sorted(set(idle_data.keys()) | set(batch_data.keys()))

    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with open(out_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "namespace",
            "workload",
            "container",
            "p50_idle_mi",
            "peak_batch_mi",
            "mem_request_mi",
            "mem_limit_mi",
            "heap_mi",
            "cpu_request_m",
        ])

        for key in all_keys:
            ns, workload, container = key

            idle_mem = idle_data.get(key, {}).get("mem", [0.0])
            idle_cpu = idle_data.get(key, {}).get("cpu", [0.0])
            batch_mem = batch_data.get(key, {}).get("mem", [0.0])

            p50_idle = statistics.median(idle_mem) if idle_mem else 0.0
            p50_cpu = statistics.median(idle_cpu) if idle_cpu else 0.0
            peak_batch = max(batch_mem) if batch_mem else 0.0

            jvm = (ns, workload, container) in JVM
            sidecar = is_sidecar(container)

            floor_limit = 0
            if (ns, workload, container) == ("data", "spark-worker", "spark-worker"):
                initial_rec = recommend(
                    p50_idle, peak_batch, p50_cpu, jvm=jvm, sidecar=sidecar, floor_limit_mi=0
                )
                initial_heap = initial_rec.heap_mi or 0
                floor_limit = 2560 + initial_heap + 512

            rec = recommend(
                p50_idle,
                peak_batch,
                p50_cpu,
                jvm=jvm,
                sidecar=sidecar,
                floor_limit_mi=floor_limit,
            )

            writer.writerow([
                ns,
                workload,
                container,
                f"{p50_idle:.1f}",
                f"{peak_batch:.1f}",
                rec.mem_request_mi,
                rec.mem_limit_mi,
                "" if rec.heap_mi is None else rec.heap_mi,
                rec.cpu_request_m,
            ])

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mem_profile", description="Memory and CPU profiler & right-sizing tool")
    subparsers = parser.add_subparsers(dest="command", required=True)

    sample_parser = subparsers.add_parser("sample")
    sample_parser.add_argument("--out", required=True, help="Output CSV path")
    sample_parser.add_argument("--interval", type=int, default=15, help="Sampling interval in seconds")
    sample_parser.add_argument("--minutes", type=int, required=True, help="Sampling duration in minutes")

    rec_parser = subparsers.add_parser("recommend")
    rec_parser.add_argument("--idle", required=True, help="Idle CSV path")
    rec_parser.add_argument("--batch", required=True, help="Batch CSV path")
    rec_parser.add_argument("--out", required=True, help="Output recommendation CSV path")

    args = parser.parse_args(argv)

    if args.command == "sample":
        return sample_cmd(args.out, args.interval, args.minutes)
    elif args.command == "recommend":
        return recommend_cmd(args.idle, args.batch, args.out)

    return 0


if __name__ == "__main__":
    sys.exit(main())
