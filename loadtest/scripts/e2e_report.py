#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path


def parse_ts(s: str) -> datetime | None:
    s = (s or "").strip()
    if not s:
        return None
    s = s.replace(" ", "T", 1).replace("Z", "+00:00")
    if re.search(r"[+-]\d\d$", s):
        s += ":00"
    m = re.match(r"^(.*?T[\d:]+)(?:\.(\d+))?(.*)$", s)
    if m:
        s = m.group(1) + (("." + m.group(2).ljust(6, "0")[:6]) if m.group(2) else "") + m.group(3)
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * p / 100
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def build_stages(starts, stage_seconds, run_end=None):
    starts = sorted(starts, key=lambda x: x[1])
    out = []
    for i, (n, s) in enumerate(starts):
        e = starts[i + 1][1] if i + 1 < len(starts) else s + timedelta(seconds=stage_seconds)
        if run_end is not None:
            if s >= run_end:
                continue
            e = min(e, run_end)
        out.append((n, s, e))
    return out


SAMPLE_INTERVAL_S = 15
POLL_CAP_S = 15 * 60


def _secs(a, b):
    return (b - a).total_seconds()


def stage_stats(runs, stages):
    res = []
    for n, s, e in stages:
        mine = [r for r in runs if s <= r["created_at"] < e]
        done = [r for r in mine if r["status"] == "success" and r["ended_at"] and r["started_at"]]
        queue = [_secs(r["created_at"], r["started_at"]) for r in done]
        run = [_secs(r["started_at"], r["ended_at"]) for r in done]
        e2e = [_secs(r["created_at"], r["ended_at"]) for r in done]
        hours = _secs(s, e) / 3600
        res.append({
            "n": n,
            "completed": len(done),
            "per_hour": len(done) / hours if hours > 0 else 0.0,
            "failed": sum(1 for r in mine if r["status"] in ("failed", "cancelled")),
            "timeout": sum(1 for r in mine if r["status"] not in ("failed", "cancelled")
                           and (r["ended_at"] is None or _secs(r["created_at"], r["ended_at"]) > POLL_CAP_S)),
            "queue_p50": percentile(queue, 50), "queue_p95": percentile(queue, 95),
            "run_p50": percentile(run, 50), "run_p95": percentile(run, 95),
            "e2e_p50": percentile(e2e, 50), "e2e_p95": percentile(e2e, 95),
        })
    return res


def linear_coefficient(per_hour_by_workers):
    base = per_hour_by_workers[1]
    return {k: v / (k * base) for k, v in sorted(per_hour_by_workers.items())}


def cold_starts(samples):
    out, t0, t0_desired, prev = [], None, None, None
    for s in samples:
        if s["desired"] is None or s["ready"] is None:
            continue
        if t0 is not None and s["desired"] < t0_desired:
            t0 = None
        if prev is not None and s["desired"] > prev:
            if s["ready"] >= s["desired"]:
                out.append(float(SAMPLE_INTERVAL_S))
            elif t0 is None:
                t0, t0_desired = s["ts"], s["desired"]
        if t0 is not None and s["ready"] >= s["desired"]:
            out.append(_secs(t0, s["ts"]))
            t0 = None
        prev = s["desired"]
    return out


def load_runs(path):
    runs, skipped = [], 0
    with open(path, newline="") as f:
        for r in csv.reader(f):
            if r and r[0] == "id":
                continue
            try:
                row = {"id": r[0], "status": r[1], "created_at": parse_ts(r[2]),
                       "started_at": parse_ts(r[3]), "ended_at": parse_ts(r[4])}
                if row["created_at"] is None or row["status"] not in (
                        "queued", "running", "success", "failed", "cancelled"):
                    raise ValueError(r)
                runs.append(row)
            except (IndexError, ValueError):
                skipped += 1
    return runs, skipped


def _int(x):
    x = (x or "").strip()
    return int(x) if x.lstrip("-").isdigit() else None


def load_samples(path):
    with open(path, newline="") as f:
        return [{"ts": parse_ts(r["ts"]), "desired": _int(r["desired_replicas"]),
                 "ready": _int(r["ready_replicas"]), "queued": _int(r["queued"]),
                 "running": _int(r["running"]), "lag": _int(r["kafka_lag"])}
                for r in csv.DictReader(f)]


def parse_log(text):
    starts = [(int(m.group(1)), parse_ts(m.group(2)))
              for m in re.finditer(r"E2E_STAGE (\d+) (\d{4}-\d\d-\d\dT[\d:.]+Z)", text)]
    times = re.findall(r'time="(\d{4}-\d\d-\d\dT[\d:.]+Z)"', text)
    return starts, (parse_ts(times[-1]) if times else None)


def render_svg(samples, width=900, height=420):
    pts = [s for s in samples if s["ts"]]
    if len(pts) < 2:
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="60"><text x="10" y="30">không đủ mẫu</text></svg>\n'
    t0, t1 = pts[0]["ts"], pts[-1]["ts"]
    span = max(_secs(t0, t1), 1.0)
    left, right, pad = 60, 20, 30
    pw = (height - 3 * pad) / 2

    def panel(idx, series, title):
        top = pad + idx * (pw + pad)
        vmax = max([v for _, ys, _c in series for v in ys if v is not None] + [1])
        out = [f'<text x="{left}" y="{top - 8}" font-size="13" fill="currentColor">{title}</text>',
               f'<rect x="{left}" y="{top}" width="{width - left - right}" height="{pw}" fill="none" stroke="#888"/>',
               f'<text x="{left - 6}" y="{top + 10}" font-size="11" text-anchor="end" fill="currentColor">{vmax}</text>',
               f'<text x="{left - 6}" y="{top + pw}" font-size="11" text-anchor="end" fill="currentColor">0</text>']
        for k, (label, ys, color) in enumerate(series):
            xy = [f"{left + _secs(t0, p['ts']) / span * (width - left - right):.1f},"
                  f"{top + pw - (y / vmax) * pw:.1f}" for p, y in zip(pts, ys) if y is not None]
            if xy:
                out.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{" ".join(xy)}"/>')
            out.append(f'<text x="{left + 8 + k * 150}" y="{top + 14}" font-size="11" fill="{color}">{label}</text>')
        return out

    qr = [(p["queued"] or 0) + (p["running"] or 0) if p["queued"] is not None else None for p in pts]
    body = (panel(0, [("desired", [p["desired"] for p in pts], "#2a6fdb"), ("ready", [p["ready"] for p in pts], "#d9822b")],
                  "replica alpha-worker")
            + panel(1, [("queued+running", qr, "#2a9d5c"), ("kafka lag", [p["lag"] for p in pts], "#c0392b")],
                    "hàng đợi và lag"))
    foot = f'<text x="{left}" y="{height - 6}" font-size="11" fill="currentColor">{t0:%H:%M:%S}Z - {t1:%H:%M:%S}Z (UTC)</text>'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" font-family="sans-serif">'
            + "".join(body) + foot + "</svg>\n")


def _f(v, nd=0):
    return "-" if v is None else f"{v:.{nd}f}"


def render_report(stats, samples, summary, colds, linear, no_stages=False, skipped=0, samples_missing=False):
    m = (summary or {}).get("metrics", {})
    L = ["# Báo cáo e2e simulate", "",
         "## Theo mức tải N (nguồn: Postgres, giây trừ khi ghi khác)", ""]
    if no_stages:
        L += ["KHÔNG tìm thấy dòng E2E_STAGE trong k6.log -- không dựng được cửa sổ mức tải, bảng theo N để trống.", ""]
    L += ["| N | xong | lượt/giờ | failed | timeout | chờ p50 | chờ p95 | chạy p50 | chạy p95 | đầu-cuối p50 | đầu-cuối p95 |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in stats:
        L.append(f"| {s['n']} | {s['completed']} | {_f(s['per_hour'], 1)} | {s['failed']} | {s['timeout']} | "
                 f"{_f(s['queue_p50'])} | {_f(s['queue_p95'])} | {_f(s['run_p50'])} | {_f(s['run_p95'])} | "
                 f"{_f(s['e2e_p50'])} | {_f(s['e2e_p95'])} |")
    L += ["", "timeout = run chưa kết thúc hoặc kết thúc sau > 900 s kể từ created_at (vòng k6 chạm trần 15 phút; "
          "spec §6); các run muộn này vẫn nằm trong p50/p95. failed = failed/cancelled."]
    if skipped:
        L.append(f"dòng bỏ qua khi đọc runs.csv: {skipped}")
    L += ["", "## Phía k6 (summary.json)", ""]
    for c in ("e2e_timeouts", "e2e_errors"):
        L.append(f"- `{c}`: {_f(m.get(c, {}).get('values', {}).get('count'))}")
    L += ["", "| endpoint | p99 ms |", "|---|---|"]
    eps = sorted(k for k in m if k.startswith("http_req_duration{endpoint:"))
    for k in eps:
        L.append(f"| {k[len('http_req_duration{endpoint:'):-1]} | {_f(m[k]['values'].get('p(99)'), 1)} |")
    if not eps:
        L.append("| (không có) | - |")
    L += ["", "## Cold start (từ mẫu 15 s, độ phân giải 15 s)", ""]
    L.append("- " + (", ".join(f"{c:.0f} s" for c in colds) if colds else "không có lần tăng replica nào trong mẫu"))
    L.append("- Lần tăng mà ready đã bằng desired ngay trong cùng một mẫu được ghi 15 s (nghĩa là <= 15 s).")
    L.append("- Số chính xác hơn: event pod (Task 8 Step 9).")
    if linear:
        L += ["", "## Hệ số tuyến tính", "", "| worker | lượt/giờ | hệ số |", "|---|---|---|"]
        co = linear_coefficient(linear)
        L += [f"| {k} | {linear[k]:g} | {co[k]:.2f} |" for k in sorted(linear)]
    L += ["", "## Hình", "", "![replica, hàng đợi, lag](samples.svg)", "",
          ("không có samples.csv — sampler không chạy. " if samples_missing else "")
          + f"Số mẫu: {len(samples)} (mỗi 15 s). Hình là SVG vẽ tay vì matplotlib không có trên host.", ""]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--samples", required=True)
    ap.add_argument("--k6-log", required=True)
    ap.add_argument("--summary", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stage-seconds", type=int, default=1800)
    ap.add_argument("--run-end", default="")
    ap.add_argument("--linear", default="", help="1=40,2=76,3=108 (lượt/giờ theo số worker)")
    a = ap.parse_args(argv)
    starts, last_log_ts = parse_log(Path(a.k6_log).read_text())
    run_end = parse_ts(a.run_end) or last_log_ts
    stages = build_stages(starts, a.stage_seconds, run_end)
    sam = Path(a.samples)
    samples = load_samples(a.samples) if sam.exists() and sam.stat().st_size else []
    samples_missing = not samples
    sp = Path(a.summary)
    summary = json.loads(sp.read_text()) if sp.exists() and sp.stat().st_size else {}
    linear = {int(k): float(v) for k, v in (kv.split("=") for kv in a.linear.split(",") if kv)}
    out = Path(a.out)
    (out.parent / "samples.svg").write_text(render_svg(samples))
    rp = Path(a.runs)
    runs, skipped = load_runs(a.runs) if rp.exists() and rp.stat().st_size else ([], 0)
    out.write_text(render_report(stage_stats(runs, stages), samples, summary, cold_starts(samples), linear,
                                 no_stages=not starts, skipped=skipped, samples_missing=samples_missing))


if __name__ == "__main__":
    main()
