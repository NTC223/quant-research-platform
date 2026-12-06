from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from dataclasses import dataclass, field

_ENDPOINT_KEY = re.compile(r"^http_req_duration\{scenario:rps_(\d+),endpoint:(\w+)\}$")
_STEP_KEY = re.compile(r"^http_req_duration\{scenario:rps_(\d+),slo:1\}$")


@dataclass(frozen=True)
class Step:
    rate: int
    iterations: int
    achieved_rps: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    err_rate: float
    dropped: int
    endpoint_p99_ms: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Ceiling:
    rate: int | None
    limited_by: str


def _values(metrics: dict, key: str) -> dict:
    return (metrics.get(key) or {}).get("values") or {}


def parse_steps(summary: dict, step_seconds: int, durations: dict[int, float] | None = None) -> list[Step]:
    metrics = summary.get("metrics") or {}
    rates = sorted(int(m.group(1)) for k in metrics if (m := _STEP_KEY.match(k)))
    steps = []
    for rate in rates:
        sc = f"rps_{rate}"
        iterations = int(_values(metrics, f"iterations{{scenario:{sc}}}").get("count", 0))
        dur = _values(metrics, f"http_req_duration{{scenario:{sc},slo:1}}")
        if iterations == 0 or "p(99)" not in dur:
            continue
        endpoint_p99 = {}
        for k in metrics:
            m = _ENDPOINT_KEY.match(k)
            if m and int(m.group(1)) == rate and "p(99)" in _values(metrics, k):
                endpoint_p99[m.group(2)] = float(_values(metrics, k)["p(99)"])
        steps.append(
            Step(
                rate=rate,
                iterations=iterations,
                achieved_rps=iterations / ((durations or {}).get(rate) or step_seconds),
                p50_ms=float(dur.get("p(50)", 0.0)),
                p95_ms=float(dur.get("p(95)", 0.0)),
                p99_ms=float(dur["p(99)"]),
                err_rate=float(_values(metrics, f"http_req_failed{{scenario:{sc},slo:1}}").get("rate", 0.0)),
                dropped=int(_values(metrics, f"dropped_iterations{{scenario:{sc}}}").get("count", 0)),
                endpoint_p99_ms=endpoint_p99,
            )
        )
    return steps


def step_failure(step: Step, slo_p99_ms: float = 500.0, slo_err: float = 0.01) -> str | None:
    if not step.p99_ms < slo_p99_ms:
        return "slo_p99"
    if not step.err_rate < slo_err:
        return "slo_err"
    if step.dropped > 0:
        return "dropped"
    return None


def find_ceiling(steps: list[Step], slo_p99_ms: float = 500.0, slo_err: float = 0.01) -> Ceiling:
    last_ok = None
    for step in steps:
        reason = step_failure(step, slo_p99_ms, slo_err)
        if reason:
            return Ceiling(last_ok, reason)
        last_ok = step.rate
    return Ceiling(last_ok, "not_reached")


_BASELINE_SECONDS = 60
_STEP_SKIP_SECONDS = 20


def _epoch(iso: str | None) -> float | None:
    if not iso:
        return None
    from datetime import datetime

    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _rates(meta: dict) -> list[int]:
    return [int(r) for r in str(meta.get("rates") or "").split(",") if r.strip().isdigit()]


def step_durations(meta: dict) -> dict[int, float]:
    t0, end = _epoch(meta.get("scenario_started_at")), _epoch(meta.get("finished_at"))
    step = int(meta.get("step_seconds") or 120)
    if t0 is None or end is None:
        return {}
    out = {}
    for i, rate in enumerate(_rates(meta)):
        a = t0 + _BASELINE_SECONDS + i * step
        if end <= a:
            break
        out[rate] = float(min(step, end - a))
    return out


def step_cgroup(text: str, t0: float, step_seconds: int, rates: list[int]) -> dict[int, tuple]:
    from cgroup_stats import parse_samples

    samples = parse_samples(text)
    out = {}
    for i, rate in enumerate(rates):
        a = t0 + _BASELINE_SECONDS + i * step_seconds + _STEP_SKIP_SECONDS
        b = t0 + _BASELINE_SECONDS + (i + 1) * step_seconds
        best = None
        for rows in samples.values():
            w = [r for r in rows if a <= r[0] <= b]
            if len(w) < 2 or w[-1][0] <= w[0][0] or w[-1][1] < w[0][1]:
                continue
            cpu = (w[-1][1] - w[0][1]) / 1e9 / (w[-1][0] - w[0][0])
            dp = w[-1][2] - w[0][2]
            thr = (w[-1][3] - w[0][3]) / dp if dp > 0 else None
            if best is None or cpu > best[0]:
                best = (cpu, thr)
        if best:
            out[rate] = best
    return out


_NEAR_EMPTY_ROWS = 1000


def warnings(meta: dict, server: dict, steps: list[Step], token: dict | None = None) -> list[str]:
    out = []
    before, after = server.get("api_restarts_before"), server.get("api_restarts_after")
    if before is not None and after is not None and after > before:
        out.append(
            f"Pod API restart {after - before} lần trong lúc chạy — lần chạy hỏng (target `pod` mất IP, "
            "số nấc sau restart không đáng tin)."
        )
    if server.get("api_pods_replaced") and meta.get("scenario") != "coldstart":
        out.append(
            "Pod API bị thay trong lúc chạy (helm upgrade / eviction / rollout từ nơi khác) — lần chạy hỏng: "
            "target `pod` có thể đã mất IP, các nấc sau thời điểm đó không đáng tin."
        )
    rows = server.get("row_counts") or {}
    thin = [t for t in ("alphas", "alpha_runs") if rows.get(t) is not None and rows[t] < _NEAR_EMPTY_ROWS]
    if thin:
        out.append(
            "DB gần rỗng (" + ", ".join(f"{t}={rows[t]}" for t in thin) + f" < {_NEAR_EMPTY_ROWS}) — list endpoint "
            "trả ít dòng nên trần đo được lạc quan hơn production đầy dữ liệu."
        )
    if meta.get("target") == "pod":
        out.append(
            "Target `pod`: pod API còn lại vẫn phục vụ người dùng thật và dùng chung Postgres — tải nền đó "
            "nằm trong số đo."
        )
    if token and (token.get("errors") or token.get("fail_rate")):
        out.append(
            f"Lỗi token: {token.get('errors') or 0} iteration hỏng vì token, request token lỗi "
            f"{(token.get('fail_rate') or 0) * 100:.2f}% — các iteration đó không có mẫu SLO, nấc có thể qua trên "
            "ít request hơn rate (kiểm USERS có vượt số user đã provision không)."
        )
    dropped = [s.rate for s in steps if s.dropped > 0]
    if dropped:
        out.append(
            "Nấc có dropped iterations — k6 không phát đủ request đúng hạn: thường vì mọi VU đang chờ server chậm "
            "(độ trễ × rate > số VU), hiếm hơn vì k6 thiếu CPU. Nấc chỉ không hợp lệ khi SLO còn qua: "
            + ", ".join(f"{r} rps" for r in dropped)
        )
    return out


_BUCKET_KEY = re.compile(r"^http_req_duration\{bucket:(\d+)\}$")


def coldstart_buckets(summary: dict) -> list[dict]:
    metrics = summary.get("metrics") or {}
    out = []
    for k in metrics:
        m = _BUCKET_KEY.match(k)
        if not m:
            continue
        i = int(m.group(1))
        dur = _values(metrics, k)
        if not dur.get("count"):
            continue
        out.append(
            {
                "t": i * 10,
                "p99_ms": float(dur.get("p(99)", 0.0)),
                "max_ms": float(dur.get("max", 0.0)),
                "err_rate": float(_values(metrics, f"http_req_failed{{bucket:{i}}}").get("rate", 0.0)),
                "count": int(dur["count"]),
            }
        )
    return sorted(out, key=lambda b: b["t"])


def token_stats(summary: dict) -> dict:
    m = summary.get("metrics") or {}
    return {
        "requests": _values(m, "http_reqs{endpoint:token}").get("count"),
        "fail_rate": _values(m, "http_req_failed{endpoint:token}").get("rate"),
        "errors": _values(m, "token_errors").get("count"),
    }


_COLDSTART_ERR = re.compile(r"COLDSTART_ERR \S+ (\d+)")


def coldstart_errors(k6_log: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for m in _COLDSTART_ERR.finditer(k6_log or ""):
        out[m.group(1)] = out.get(m.group(1), 0) + 1
    return out


def _show(v) -> str:
    return "—" if v is None else str(v)


def _fmt(v, unit="", nd=1):
    return "—" if v is None else f"{v:.{nd}f}{unit}"


def _header(meta: dict) -> list[str]:
    return [
        f"# Load-test `{_show(meta.get('scenario'))}` → `{_show(meta.get('target'))}`",
        "",
        f"- Target: `{_show(meta.get('target_url'))}`",
        f"- Danh tính (USERS): {_show(meta.get('users'))}",
        f"- k6 chạy trên node: `{_show(meta.get('k6_node'))}`",
        f"- Thời gian: {_show(meta.get('started_at'))} → {_show(meta.get('finished_at'))}",
    ] + (
        [f"- Endpoint loại khỏi workload: {', '.join(meta['excluded_endpoints'].split(','))}"]
        if meta.get("excluded_endpoints")
        else []
    ) + [
        "",
    ]


def _server_block(server: dict) -> list[str]:
    rows = server.get("row_counts") or {}
    mem = server.get("api_mem_bytes_max")
    return [
        "## Phía server",
        "",
        f"- CPU max của một pod API: {_fmt(server.get('api_cpu_cores_max'), ' core', 3)}",
        f"- Tỷ lệ chu kỳ CFS bị throttle max (một pod): {_fmt(server.get('api_throttled_ratio_max'), '', 3)}",
        f"- Bộ nhớ max của một pod API: {_fmt(None if mem is None else mem / 1024 / 1024, ' MiB', 0)}",
        f"- Kết nối Postgres từ pod API max: {_show(server.get('pg_connections_max'))} "
        f"(toàn DB max: {_show(server.get('pg_connections_total_max'))})",
        f"- Restart pod API: {_show(server.get('api_restarts_before'))} → {_show(server.get('api_restarts_after'))}",
        "- Số dòng: " + (", ".join(f"{k}={_show(v)}" for k, v in rows.items()) or "—"),
        "",
    ]


def _ceiling_block(meta: dict, summary: dict, steps: list[Step], cgroup_text: str = "") -> list[str]:
    ceiling = find_ceiling(steps)
    if ceiling.rate is None:
        head = f"Trần: **dưới nấc thấp nhất** (giới hạn bởi `{ceiling.limited_by}`)"
    else:
        head = f"Trần: **{ceiling.rate} req/s** (giới hạn bởi `{ceiling.limited_by}`)"
    lines = ["## Trần", "", head, ""]
    base = _values(summary.get("metrics") or {}, "http_req_duration{scenario:baseline_health}")
    if base:
        lines += [
            f"Baseline `/health` (không auth, không DB): p50 {_fmt(base.get('p(50)'), ' ms')}, "
            f"p99 {_fmt(base.get('p(99)'), ' ms')}",
            "",
        ]
    t0 = _epoch(meta.get("scenario_started_at"))
    cg = step_cgroup(cgroup_text, t0, int(meta.get("step_seconds") or 120), _rates(meta)) if (t0 and cgroup_text) else {}
    lines += [
        "| rate | đạt rps | p50 ms | p95 ms | p99 ms | lỗi % | dropped | hợp lệ | CPU pod | throttle |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in steps:
        reason = step_failure(s)
        cpu, thr = cg.get(s.rate, (None, None))
        thr_txt = "—" if thr is None else f"{thr * 100:.0f}%"
        lines.append(
            f"| {s.rate} | {s.achieved_rps:.1f} | {s.p50_ms:.1f} | {s.p95_ms:.1f} | {s.p99_ms:.1f} | "
            f"{s.err_rate * 100:.2f} | {s.dropped} | {'qua' if reason is None else reason} | "
            f"{_fmt(cpu, '', 2)} | {thr_txt} |"
        )
    if any(s.dropped > 0 for s in steps):
        bound = int(meta.get("max_vus") or 500) / int(meta.get("step_seconds") or 120)
        lines += ["", f"Nấc có dropped: rps đạt có thể cao hơn thật tối đa {bound:.1f} rps (VU đang bay lúc hết nấc)."]
    tok = token_stats(summary)
    if tok["requests"] is not None:
        lines += [
            "",
            f"Token: {tok['requests']} request, lỗi {(tok['fail_rate'] or 0) * 100:.2f}%, "
            f"{tok['errors'] or 0} iteration hỏng vì token (không tính vào SLO, spec §4.2).",
        ]
    at = next((s for s in steps if s.rate == ceiling.rate), None)
    if at and at.endpoint_p99_ms:
        lines += ["", f"p99 theo endpoint ở nấc trần ({at.rate} rps):", ""]
        lines += [f"- `{ep}`: {v:.1f} ms" for ep, v in sorted(at.endpoint_p99_ms.items())]
    return lines + [""]


def _ready_delays(meta: dict, server: dict) -> list[str]:
    t_roll = _epoch(meta.get("rollout_at"))
    out = []
    for item in server.get("new_pod_started_at") or []:
        pod, _, ts = item.partition(": ")
        t = _epoch(ts.strip()) if ts else None
        if t_roll is not None and t is not None:
            out.append(f"{pod} sẵn sàng sau {t - t_roll:.1f} s")
    return out


def _coldstart_block(meta: dict, summary: dict, server: dict, k6_log: str = "") -> list[str]:
    buckets = coldstart_buckets(summary)
    errs = coldstart_errors(k6_log)
    lines = [
        "## Cold-start",
        "",
        f"- Bucket t=0 lúc: {_show(meta.get('scenario_started_at'))}",
        f"- `rollout restart` lúc: {_show(meta.get('rollout_at'))}",
        "- Pod mới `application.started`: " + (", ".join(server.get("new_pod_started_at") or []) or "—"),
        "- Từ restart tới pod mới sẵn sàng: " + (", ".join(_ready_delays(meta, server)) or "—"),
        "- Lỗi theo status (0 = không có response): "
        + (", ".join(f"{k}×{v}" for k, v in sorted(errs.items())) or "không có"),
        "",
        "| t (s) | số req | p99 ms | max ms | lỗi % |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {b['t']} | {b['count']} | {b['p99_ms']:.1f} | {b['max_ms']:.1f} | {b['err_rate'] * 100:.2f} |"
        for b in buckets
    ]
    return lines + [""]


def render_report(meta: dict, summary: dict, server: dict, cgroup_text: str = "", k6_log: str = "") -> str:
    lines = _header(meta)
    steps = parse_steps(summary, int(meta.get("step_seconds") or 120), durations=step_durations(meta))
    if not meta.get("smoke_passed", False):
        lines += [
            "## Smoke ĐỎ",
            "",
            "Smoke không qua trên target này — không chạy ceiling/coldstart (spec §5). Xem `k6.log` "
            "(`SMOKE_AUTH_FAIL` = token bị API/oauth2-proxy từ chối; spec §4.1–4.2: ghi nhận, không sửa cấu hình).",
            "",
        ]
    elif meta.get("scenario") == "ceiling":
        lines += _ceiling_block(meta, summary, steps, cgroup_text)
    elif meta.get("scenario") == "coldstart":
        lines += _coldstart_block(meta, summary, server, k6_log)
    else:
        lines += ["## Smoke xanh", ""]
    lines += _server_block(server)
    warns = warnings(meta, server, steps, token_stats(summary))
    if warns:
        lines += ["## Cảnh báo", ""] + [f"- {w}" for w in warns] + [""]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: loadtest_report.py <run_dir>")
        return 2
    run_dir = Path(argv[1])

    def load(name):
        p = run_dir / f"{name}.json"
        return json.loads(p.read_text()) if p.exists() else {}

    out = run_dir / "report.md"
    def text(name):
        p = run_dir / name
        return p.read_text() if p.exists() else ""

    out.write_text(render_report(load("meta"), load("summary"), load("server"),
                                 text("cgroup_samples.txt"), text("k6.log")))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
