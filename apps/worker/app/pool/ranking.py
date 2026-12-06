from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
from typing import Any

RANKED, NEW, UNDEFINED, STALE = "ranked", "new", "undefined", "stale"


@dataclass(frozen=True)
class AlphaMetric:
    alpha_id: int
    has_row: bool
    points: int
    sharpe: float | None = None
    cumulative_pnl: float = 0.0
    drawdown: float = 0.0
    turnover: float = 0.0
    ir: float | None = None


@dataclass(frozen=True)
class RankRow:
    alpha_id: int
    rank_status: str
    rank_position: int | None
    rank_score: float | None
    snapshot: dict[str, Any] = field(default_factory=dict)

    @property
    def z(self) -> dict[str, Any]:
        return self.snapshot


def classify(
    metric: AlphaMetric,
    lookback_m: int = 250,
    ir: float | None = None,
    **kwargs: Any,
) -> str:
    if "sharpe_window" in kwargs and lookback_m == 250:
        lookback_m = int(kwargs["sharpe_window"])

    if not metric.has_row:
        return STALE
    if metric.points < lookback_m:
        return NEW
    actual_ir = ir if ir is not None else metric.ir
    if actual_ir is None:
        return UNDEFINED
    return RANKED


def _prior_weights(
    day_keys: list[Any],
    actual_mega: dict[Any, float],
    *,
    today: float,
    history: dict[Any, float],
) -> list[float]:
    known = sorted(history)
    out: list[float] = []
    for day in day_keys:
        if day not in actual_mega:
            out.append(today)
            continue
        idx = bisect_left(known, day)
        out.append(float(history[known[idx - 1]]) if idx > 0 else 0.0)
    return out


def compute_rank_scores(
    returns: dict[int, Any] | list[AlphaMetric] | Any,
    weights: dict[int, float],
    mega_returns: dict[Any, float] | Any | None = None,
    dates: list[Any] | None = None,
    lookback_m: int = 250,
    weight_history: dict[int, dict[Any, float]] | None = None,
    session_days: list[Any] | None = None,
) -> dict[int, tuple[float | None, dict[str, Any]]]:
    import numpy as np
    from app.pool.mega import incremental_ir, p_minus_i

    returns_dict: dict[int, np.ndarray] = {}
    window_dates: list[Any] | None = None

    if hasattr(returns, "columns") and "alpha_id" in returns.columns:
        col_id = "alpha_id"
        df = returns
        all_dates = sorted(session_days) if session_days is not None else df["date"].unique().sort().to_list()
        if len(all_dates) > lookback_m:
            window_dates = all_dates[-lookback_m:]
        else:
            window_dates = all_dates

        date_set = set(window_dates)
        df_win = df.filter(df["date"].is_in(date_set))
        r_map: dict[tuple[int, Any], float] = {
            (int(row[col_id]), row["date"]): float(row["r"])
            for row in df_win.iter_rows(named=True)
        }
        all_vids = set(df[col_id].unique().to_list())
        for vid in all_vids:
            arr = np.array([r_map.get((vid, d), 0.0) for d in window_dates], dtype=float)
            returns_dict[vid] = arr
    elif isinstance(returns, list):
        for m in returns:
            if hasattr(m, "returns") and m.returns is not None:
                returns_dict[m.alpha_id] = np.asarray(m.returns, dtype=float)
    elif isinstance(returns, dict):
        for vid, r in returns.items():
            returns_dict[vid] = np.asarray(r, dtype=float)
        if dates is not None:
            if len(dates) > lookback_m:
                window_dates = dates[-lookback_m:]
            else:
                window_dates = dates

    if not returns_dict:
        return {}

    sliced_returns: dict[int, np.ndarray] = {}
    for vid, r in returns_dict.items():
        if len(r) >= lookback_m:
            sliced_returns[vid] = r[-lookback_m:]
        else:
            sliced_returns[vid] = r

    eligible_lens = [len(r) for r in sliced_returns.values() if len(r) >= lookback_m]
    if not eligible_lens:
        return {
            vid: (None, {"backfilled_days": 0, "ir": None})
            for vid in returns_dict
        }
    T = eligible_lens[0]

    actual_mega: dict[Any, float] = {}
    if mega_returns is not None:
        if hasattr(mega_returns, "columns") and "daily_return" in mega_returns.columns:
            actual_mega = {
                row["run_date"]: float(row["daily_return"])
                for row in mega_returns.iter_rows(named=True)
                if row.get("daily_return") is not None
            }
        elif hasattr(mega_returns, "columns") and "r" in mega_returns.columns:
            actual_mega = {
                row["date"]: float(row["r"])
                for row in mega_returns.iter_rows(named=True)
                if row.get("r") is not None
            }
        elif isinstance(mega_returns, dict):
            actual_mega = {k: float(v) for k, v in mega_returns.items() if v is not None}
        elif isinstance(mega_returns, (list, np.ndarray)):
            arr_mega = np.asarray(mega_returns, dtype=float)
            if len(arr_mega) >= T:
                actual_mega = {idx: arr_mega[-T + idx] for idx in range(T) if not np.isnan(arr_mega[-T + idx])}

    r_p = np.zeros(T, dtype=float)
    backfilled_days = 0
    day_keys = [
        window_dates[t] if window_dates is not None and t < len(window_dates) else t
        for t in range(T)
    ]
    if weight_history is None and any(d in actual_mega for d in day_keys):
        raise ValueError(
            "weight_history là bắt buộc khi cửa sổ có return thực tế của mega-alpha (Spec §5.5)"
        )

    for t, d_key in enumerate(day_keys):
        if d_key in actual_mega:
            r_p[t] = actual_mega[d_key]
        else:
            backfilled_days += 1
            day_sum = 0.0
            for vid, r_arr in sliced_returns.items():
                if len(r_arr) == T:
                    w = float(weights.get(vid, 0.0))
                    day_sum += w * float(r_arr[t])
            r_p[t] = day_sum

    out: dict[int, tuple[float | None, dict[str, Any]]] = {}
    for vid, r_arr in sliced_returns.items():
        if len(r_arr) < lookback_m:
            out[vid] = (None, {"backfilled_days": backfilled_days, "ir": None})
            continue

        w_prev = _prior_weights(
            day_keys,
            actual_mega,
            today=float(weights.get(vid, 0.0)),
            history=(weight_history or {}).get(vid, {}),
        )
        std_r = float(np.std(r_arr, ddof=1))
        if std_r < 1e-12 or np.isnan(std_r):
            out[vid] = (None, {"backfilled_days": backfilled_days, "ir": None})
            continue

        r_p_minus = p_minus_i(r_p, r_arr, w_prev)
        ir_val = incremental_ir(r_arr, r_p_minus)
        out[vid] = (ir_val, {"backfilled_days": backfilled_days, "ir": ir_val})

    return out


def assign_positions(
    metrics: list[AlphaMetric],
    scores: dict[int, tuple[float | None, dict[str, Any]]],
    lookback_m: int = 250,
    **kwargs: Any,
) -> list[RankRow]:
    if "sharpe_window_by_vid" in kwargs and lookback_m == 250:
        first_w = next(iter(kwargs["sharpe_window_by_vid"].values()), None)
        if first_w is not None:
            lookback_m = int(first_w)

    status_map: dict[int, str] = {}
    for m in metrics:
        score_tuple = scores.get(m.alpha_id)
        ir_val = score_tuple[0] if score_tuple is not None else None
        status_map[m.alpha_id] = classify(m, lookback_m=lookback_m, ir=ir_val)

    eligible = [m for m in metrics if status_map[m.alpha_id] == RANKED]

    ordered = sorted(
        eligible,
        key=lambda m: (-float(scores[m.alpha_id][0]), m.alpha_id),
    )
    position = {m.alpha_id: i + 1 for i, m in enumerate(ordered)}

    rows: list[RankRow] = []
    for m in metrics:
        aid = m.alpha_id
        st = status_map[aid]
        score_tuple = scores.get(aid)
        score = score_tuple[0] if score_tuple is not None else None
        meta = score_tuple[1] if score_tuple is not None else {}
        if st == RANKED:
            rows.append(RankRow(aid, RANKED, position[aid], score, meta))
        else:
            rows.append(RankRow(aid, st, None, None, meta))

    return rows
