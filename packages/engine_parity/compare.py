from __future__ import annotations

import math
from typing import Any

from engine_parity.alphas import AlphaSpec
from engine_parity.results import AlphaResult

YEARLY_KEYS = (
    "sharpe",
    "turnover",
    "returns",
    "drawdown",
    "margin",
    "fitness",
    "long_count",
    "short_count",
    "pnl",
)


class WindowMismatch(Exception):
    pass


def _pearson_correlation(x: list[float], y: list[float]) -> float | None:
    n = len(x)
    if n < 3:
        return None
    mean_x = sum(x) / n
    mean_y = sum(y) / n
    diff_x = [val - mean_x for val in x]
    diff_y = [val - mean_y for val in y]

    var_x = sum(d * d for d in diff_x)
    var_y = sum(d * d for d in diff_y)

    if var_x <= 0.0 or var_y <= 0.0:
        return None

    covariance = sum(dx * dy for dx, dy in zip(diff_x, diff_y))
    corr = covariance / math.sqrt(var_x * var_y)
    if corr > 1.0:
        corr = 1.0
    elif corr < -1.0:
        corr = -1.0
    return corr


def compare_alpha(ours: AlphaResult, brain: AlphaResult) -> dict[str, Any]:
    ours_window = ours.provenance.get("window")
    brain_window = brain.provenance.get("window")
    if ours_window != brain_window:
        raise WindowMismatch(
            f"{ours.alpha_id}: cửa sổ ta {ours_window} khác BRAIN {brain_window}"
        )

    has_daily = bool(ours.daily) and bool(brain.daily)
    ours_daily_dict = dict(ours.daily)
    brain_daily_dict = dict(brain.daily)

    ours_dates = set(ours_daily_dict.keys())
    brain_dates = set(brain_daily_dict.keys())

    common_dates = sorted(ours_dates & brain_dates)
    n_common_days = len(common_dates)
    days_only_ours = len(ours_dates - brain_dates)
    days_only_brain = len(brain_dates - ours_dates)

    daily_corr: float | None = None
    top_days: list[dict[str, Any]] = []

    if has_daily and common_dates:
        x = [ours_daily_dict[d] for d in common_dates]
        y = [brain_daily_dict[d] for d in common_dates]
        daily_corr = _pearson_correlation(x, y)

        diffs = []
        for d in common_dates:
            val_ours = ours_daily_dict[d]
            val_brain = brain_daily_dict[d]
            diff = val_ours - val_brain
            diffs.append({
                "date": d,
                "ours": val_ours,
                "brain": val_brain,
                "diff": diff,
                "abs_diff": abs(diff),
            })
        diffs.sort(key=lambda item: (-item["abs_diff"], item["date"]))
        top_days = [
            {"date": item["date"], "ours": item["ours"], "brain": item["brain"], "diff": item["diff"]}
            for item in diffs[:20]
        ]

    all_years = sorted(set(ours.yearly.keys()) | set(brain.yearly.keys()))
    yearly_comp: dict[int, dict[str, Any]] = {}
    for yr in all_years:
        yr_ours = ours.yearly.get(yr)
        yr_brain = brain.yearly.get(yr)
        yr_dict: dict[str, Any] = {}
        for k in YEARLY_KEYS:
            v_ours = yr_ours.get(k) if yr_ours else None
            v_brain = yr_brain.get(k) if yr_brain else None
            v_diff = None
            if v_ours is not None and v_brain is not None:
                v_diff = v_ours - v_brain
            yr_dict[k] = {"ours": v_ours, "brain": v_brain, "diff": v_diff}
        yearly_comp[yr] = yr_dict

    summary_comp: dict[str, Any] = {}
    all_summary_keys = sorted(set(ours.summary.keys()) | set(brain.summary.keys()))
    for k in all_summary_keys:
        v_ours = ours.summary.get(k)
        v_brain = brain.summary.get(k)
        v_diff = None
        if isinstance(v_ours, (int, float)) and isinstance(v_brain, (int, float)):
            v_diff = v_ours - v_brain
        summary_comp[k] = {"ours": v_ours, "brain": v_brain, "diff": v_diff}

    return {
        "alpha_id": ours.alpha_id,
        "has_daily": has_daily,
        "n_common_days": n_common_days,
        "days_only_ours": days_only_ours,
        "days_only_brain": days_only_brain,
        "daily_corr": daily_corr,
        "top_days": top_days,
        "yearly": yearly_comp,
        "summary": summary_comp,
    }


def _fmt(val: Any) -> str:
    if val is None:
        return "—"
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return "—"
        return f"{val:.4g}"
    if isinstance(val, int):
        return str(val)
    return str(val)


def render_report(
    round_no: int,
    label: str,
    rows: list[dict[str, Any]],
    specs: list[AlphaSpec],
    missing_brain: list[AlphaSpec] | None = None,
) -> str:
    specs_by_id = {s.id: s for s in specs}
    lines: list[str] = []

    lines.append(f"# Báo cáo so sánh lượt {round_no} (nhãn: {label})")
    lines.append("")
    lines.append("## Bảng tổng hợp")
    lines.append("")
    metrics = (
        ("sharpe", "Sharpe"), ("turnover", "Turnover"), ("returns", "Returns"), ("margin", "Margin"),
        ("drawdown", "Drawdown"), ("fitness", "Fitness"), ("long_count", "Số mã mua"),
    )
    lines.append(
        "| id | Biểu thức | Cô lập | Tương quan ngày | " + " | ".join(f"{name} ta / BRAIN" for _, name in metrics) + " |"
    )
    lines.append("|---|---|---|---|" + "---|" * len(metrics))

    rows_by_id = {r["alpha_id"]: r for r in rows}

    for spec in specs:
        row = rows_by_id.get(spec.id)
        if not row:
            continue
        corr_str = _fmt(row["daily_corr"])
        cells = [
            f"{_fmt(row['summary'].get(key, {}).get('ours'))} / {_fmt(row['summary'].get(key, {}).get('brain'))}"
            for key, _ in metrics
        ]
        expr = spec.expression.replace("|", "\\|")
        isolates = spec.isolates.replace("|", "\\|")
        lines.append(f"| {spec.id} | `{expr}` | {isolates} | {corr_str} | " + " | ".join(cells) + " |")
    lines.append("")

    if missing_brain:
        lines.append("## Chưa có số BRAIN")
        lines.append("")
        for spec in missing_brain:
            lines.append(f"- **{spec.id}**: `{spec.expression}` ({spec.isolates})")
        lines.append("")

    lines.append("## Chi tiết từng alpha")
    lines.append("")

    for spec in specs:
        row = rows_by_id.get(spec.id)
        if not row:
            continue

        lines.append(f"### {spec.id}: `{spec.expression}`")
        lines.append(f"- **Cô lập**: {spec.isolates}")
        lines.append(f"- **Tương quan ngày**: {_fmt(row['daily_corr'])} ({row['n_common_days']} ngày chung)")
        lines.append("")

        lines.append("#### Thống kê theo năm")
        lines.append("")
        lines.append("| Năm | Chỉ số | Ta | BRAIN | Lệch |")
        lines.append("|---|---|---|---|---|")

        yearly_dict = row["yearly"]
        for yr in sorted(yearly_dict.keys()):
            yr_stats = yearly_dict[yr]
            for k in YEARLY_KEYS:
                data = yr_stats.get(k, {})
                v_ours = _fmt(data.get("ours"))
                v_brain = _fmt(data.get("brain"))
                v_diff = _fmt(data.get("diff"))
                lines.append(f"| {yr} | {k} | {v_ours} | {v_brain} | {v_diff} |")
        lines.append("")

        if row.get("top_days"):
            lines.append("#### 20 ngày lệch lớn nhất")
            lines.append("")
            lines.append("| Ngày | Lãi lỗ ta | Lãi lỗ BRAIN | Lệch |")
            lines.append("|---|---|---|---|")
            for td in row["top_days"]:
                d_ours = _fmt(td["ours"])
                d_brain = _fmt(td["brain"])
                d_diff = _fmt(td["diff"])
                lines.append(f"| {td['date']} | {d_ours} | {d_brain} | {d_diff} |")
            lines.append("")

    return "\n".join(lines).strip() + "\n"
