from __future__ import annotations

import json
import sys
from collections import defaultdict


def parse_samples(text: str) -> dict[str, list[tuple[float, int, int, int]]]:
    by_pod: dict[str, list[tuple[float, int, int, int]]] = defaultdict(list)
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 5:
            continue
        try:
            t, usage, periods, throttled = float(parts[0]), int(parts[2]), int(parts[3]), int(parts[4])
        except ValueError:
            continue
        by_pod[parts[1]].append((t, usage, periods, throttled))
    return {pod: sorted(rows) for pod, rows in by_pod.items()}


def cgroup_maxima(samples: dict[str, list[tuple[float, int, int, int]]]) -> dict:
    cpu_max = None
    thr_max = None
    for rows in samples.values():
        for (t0, u0, p0, h0), (t1, u1, p1, h1) in zip(rows, rows[1:]):
            dt, du, dp, dh = t1 - t0, u1 - u0, p1 - p0, h1 - h0
            if dt <= 0 or du < 0 or dp < 0 or dh < 0:
                continue
            cores = du / 1e9 / dt
            cpu_max = cores if cpu_max is None else max(cpu_max, cores)
            if dp > 0:
                ratio = dh / dp
                thr_max = ratio if thr_max is None else max(thr_max, ratio)
    return {"api_cpu_cores_max": cpu_max, "api_throttled_ratio_max": thr_max}


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        print(json.dumps(cgroup_maxima(parse_samples(f.read()))))
