"""Tính và chốt điểm Challenge theo ngày ET (P3-v2, Spec §5.6).

Chạy định kỳ lúc 03:00 America/New_York (DAG Airflow challenge_points_daily),
đọc các alpha submit thành công trong ngày ET hôm trước, tính chất lượng Quality
và lượng Quantity, chuẩn hoá theo người tốt nhất trong ngày.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
import datetime as dt
import functools
import json
import math
import os
from pathlib import Path
import sys
from typing import Any

import asyncpg
import structlog
import yaml

from app.config import settings
from app.db.pool import SEARCH_PATH, create_pool
from app.services.universe_registry import get_universe

logger = structlog.get_logger()

def _resolve_default_config_path() -> Path:
    if os.environ.get("CHALLENGE_CONFIG_DIR"):
        return Path(os.environ["CHALLENGE_CONFIG_DIR"]) / "points.yaml"
    try:
        host_p = Path(__file__).resolve().parents[4] / "configs" / "challenge" / "points.yaml"
        if host_p.exists():
            return host_p
    except IndexError:
        pass
    return Path("/configs/challenge/points.yaml")


_DEFAULT_CONFIG_PATH = _resolve_default_config_path()


@dataclass(frozen=True)
class PointsConfig:
    formula_version: str
    daily_cap: int
    universe_ref_size: int


@functools.lru_cache(maxsize=1)
def load_points_config(path: Path | str | None = None) -> PointsConfig:
    p = Path(path) if path else _DEFAULT_CONFIG_PATH
    if not p.exists():
        raise FileNotFoundError(f"Challenge points config not found: {p}")
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    for k in ("formula_version", "daily_cap", "universe_ref_size"):
        if k not in raw:
            raise KeyError(f"points.yaml thiếu khoá bắt buộc: {k!r}")
    return PointsConfig(
        formula_version=str(raw["formula_version"]),
        daily_cap=int(raw["daily_cap"]),
        universe_ref_size=int(raw["universe_ref_size"]),
    )


def quality(
    fitness: float,
    self_corr_max: float | None,
    universe_size: int,
    ref_size: int | None = None,
) -> float:
    if ref_size is None:
        ref_size = load_points_config().universe_ref_size
    sc = 0.0 if self_corr_max is None else max(0.0, float(self_corr_max))
    if sc >= 1.0 or universe_size <= 0:
        return 0.0
    mult = math.sqrt(float(ref_size) / float(universe_size))
    q = float(fitness) * (1.0 - sc) * mult
    return max(0.0, q)


def daily_points(
    users: dict[int, list[float]],
    daily_cap: int | None = None,
) -> dict[int, float]:
    if not users:
        return {}

    if daily_cap is None:
        daily_cap = load_points_config().daily_cap

    max_n = max((len(q) for q in users.values()), default=0)
    user_avg_q = {
        u: (sum(q) / len(q) if q else 0.0) for u, q in users.items()
    }
    max_q = max(user_avg_q.values(), default=0.0)

    if max_n == 0 or max_q <= 0.0:
        return {u: 0.0 for u in users}

    return {
        u: daily_cap * (len(q_list) / max_n) * (user_avg_q[u] / max_q)
        for u, q_list in users.items()
    }


async def _run_with_conn(conn: asyncpg.Connection, et_date: dt.date) -> int:
    cfg = load_points_config()
    ref_size = cfg.universe_ref_size
    daily_cap = cfg.daily_cap
    formula_version = cfg.formula_version

    rows = await conn.fetch(
        """
        SELECT
            a.user_id,
            sub.alpha_id AS alpha_id,
            sub.submitted_at,
            a.settings->>'universe' AS universe,
            rr.fitness,
            sc.max_corr AS self_correlation_max
        FROM research.alpha_submission sub
        JOIN research.alpha a ON a.id = sub.alpha_id
        JOIN alpha_runs r ON r.id = sub.is_run_id
        LEFT JOIN research.run_result rr ON rr.run_id = r.id
        LEFT JOIN LATERAL (
            SELECT max_corr
            FROM research.self_correlation_check
            WHERE run_id = r.id
            ORDER BY checked_at DESC, id DESC
            LIMIT 1
        ) sc ON true
        WHERE (sub.submitted_at AT TIME ZONE 'America/New_York')::date = $1
          AND sub.submitted_at IS NOT NULL
        ORDER BY a.user_id, sub.submitted_at ASC
        """,
        et_date,
    )

    if not rows:
        logger.info("challenge.daily_points.no_submissions", et_date=str(et_date))
        return 0

    users_q: dict[int, list[float]] = {}
    for r in rows:
        uid = int(r["user_id"])
        universe = r["universe"] or "TOP3000"
        try:
            u_spec = get_universe(universe)
            u_size = u_spec.size
        except Exception:
            u_size = ref_size

        fit = float(r["fitness"]) if r["fitness"] is not None else 0.0
        sc = float(r["self_correlation_max"]) if r["self_correlation_max"] is not None else None
        q = quality(fit, sc, u_size, ref_size=ref_size)

        users_q.setdefault(uid, []).append(q)

    points = daily_points(users_q, daily_cap)

    for uid, points_raw in points.items():
        await conn.execute(
            """
            INSERT INTO challenge_points (
                user_id,
                et_date,
                points_raw,
                formula_version
            ) VALUES ($1, $2, $3, $4)
            ON CONFLICT (user_id, et_date) DO NOTHING
            """,
            uid,
            et_date,
            points_raw,
            formula_version,
        )

    logger.info(
        "challenge.daily_points.done",
        et_date=str(et_date),
        users_count=len(users_q),
    )
    return 0


async def run(et_date: dt.date, conn: asyncpg.Connection | None = None) -> int:
    if conn is not None:
        return await _run_with_conn(conn, et_date)

    pool = await create_pool(settings.database_url, SEARCH_PATH)
    try:
        async with pool.acquire() as c:
            return await _run_with_conn(c, et_date)
    finally:
        await pool.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--et-date", required=True, type=dt.date.fromisoformat)
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.et_date)))


if __name__ == "__main__":
    main()
