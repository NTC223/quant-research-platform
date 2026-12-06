#!/usr/bin/env python
"""Kế hoạch và thực thi tính lại các đêm pool lịch sử (Task B11 / B15, P12).

Spec authority: docs/superpowers/specs/2026-11-18-audit-fixes-design.md §4 B15
Plan: docs/superpowers/plans/2026-11-18-audit-fixes-b-os-pool.md (Task 11)
Section: .superpowers/agy-runs/audit-fixes/task-B11-section.md

Khuôn CLI theo scripts/dev/wipe_lakehouse.py:
- Mặc định hoặc --plan (Step 1):
    Kiểm tra điều kiện tiên quyết, đếm số dòng sẽ xoá theo bảng,
    tính lại ngưỡng CUSUM h của từng member, kiểm build từng đêm
    trên Iceberg (curated_build_log), và in token sha256 của plan.
- Thực thi (--execute --confirm-token <token>, Step 5):
    Chỉ thực thi khi token xác nhận khớp chính xác token kế hoạch.
    Toàn bộ thực thi nằm trong MỘT transaction (rollback nếu lỗi giữa chừng):
    1. Xoá dữ liệu các bảng đích của các đêm được chọn:
       mega_alpha_run (kèm mega_alpha_target, mega_alpha_input),
       mega_alpha_tracking, alpha_cusum, alpha_ranking;
       đặt alpha_target.weight = NULL (giữ holdings).
    2. Cập nhật pool.member.h (giữ mu, sigma, mu0, sigma0, delta),
       ghi bản cũ vào pool.stop_param_history trước khi ghi đè.
    3. Chạy lại từng đêm theo đúng thứ tự DAG pool_finalize:
       run_mega_pnl(D) -> run_pool_stop(D) -> run_mega_alpha(trade_date) -> _run_rank_conn(D).
    Giữ nguyên pool.member (trừ h), pool.alpha_target (trừ weight),
    pool.alpha_tracking, submission, pool.night, pool.night_run.

Cách dùng:
    # 1. Xem kế hoạch và lấy token (chỉ đọc):
    PYTHONPATH=packages:apps/worker .venv-worker/bin/python scripts/dev/pool_rerun_nights.py --plan

    # 2. Thực thi tính lại (sau khi Công đồng ý và migration đã áp):
    PYTHONPATH=packages:apps/worker .venv-worker/bin/python scripts/dev/pool_rerun_nights.py --execute --confirm-token <token>
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any

import structlog

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def ensure_pyiceberg_env() -> None:
    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        try:
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip("'").strip('"')
                if k not in os.environ:
                    os.environ[k] = v
        except Exception:
            pass

    prefix = "PYICEBERG_CATALOG__DEFAULT__"
    os.environ.setdefault(f"{prefix}TYPE", "hive")
    os.environ.setdefault(f"{prefix}URI", "thrift://localhost:9083")
    os.environ.setdefault(
        f"{prefix}S3__ENDPOINT",
        os.environ.get("AWS_ENDPOINT_URL", "http://localhost:9000"),
    )
    os.environ.setdefault(
        f"{prefix}S3__ACCESS_KEY_ID",
        os.environ.get("AWS_ACCESS_KEY_ID", "admin"),
    )
    os.environ.setdefault(
        f"{prefix}S3__SECRET_ACCESS_KEY",
        os.environ.get("AWS_SECRET_ACCESS_KEY", "password"),
    )


ensure_pyiceberg_env()

from app.config import settings
from app.db.pool import SEARCH_PATH, create_pool, get_conn, set_pool
from app.pool.mega_cli import (
    run_mega_alpha,
    run_mega_pnl,
    run_pool_stop,
)
from app.pool.mega_db import (
    night_build_id,
    night_decision_time,
    write_stop_params,
)
from app.pool.rank_cli import _run_rank_conn
from app.pool.stops import StopParams, cusum_threshold
from app.services.universe_registry import pool_spec

logger = structlog.get_logger()


def verify_night_build(catalog: Any | None, build_id: str | None) -> tuple[bool, str]:
    if build_id is None:
        return False, "Đêm không có build_id trong pool.night_run (kind='finalize')"
    if catalog is None:
        return False, "Không thể kết nối Iceberg catalog để kiểm tra snapshot"
    try:
        from pipelines.modeling.build_log import build_by_id

        b_row = build_by_id(catalog, build_id)
        return True, f"Hợp lệ (finished_at: {b_row.finished_at})"
    except Exception as exc:
        return False, f"Không đọc được build '{build_id}' trong curated_build_log: {exc}"


async def build_plan(
    conn: Any,
    catalog: Any | None = None,
    session_dates: list[dt.date] | None = None,
) -> tuple[dict[str, Any], str]:
    if session_dates is not None:
        night_rows = await conn.fetch(
            """
            SELECT session_d, trade_date, held
              FROM pool.night
             WHERE session_d = ANY($1) AND state = 'closed'
             ORDER BY session_d ASC
            """,
            session_dates,
        )
    else:
        night_rows = await conn.fetch(
            """
            SELECT session_d, trade_date, held
              FROM pool.night
             WHERE state = 'closed'
             ORDER BY session_d ASC
            """
        )

    if not night_rows:
        raise ValueError("Không tìm thấy đêm closed nào trong pool.night để lập kế hoạch.")

    target_session_dates = [r["session_d"] for r in night_rows]
    target_trade_dates = [r["trade_date"] for r in night_rows]

    c_run = await conn.fetchval(
        "SELECT count(*) FROM pool.mega_alpha_run WHERE trade_date = ANY($1)",
        target_trade_dates,
    )
    c_target = await conn.fetchval(
        "SELECT count(*) FROM pool.mega_alpha_target WHERE trade_date = ANY($1)",
        target_trade_dates,
    )

    has_mega_input = await conn.fetchval(
        """
        SELECT 1 FROM information_schema.tables
         WHERE table_schema = 'pool' AND table_name = 'mega_alpha_input'
        """
    )
    if has_mega_input:
        c_input = await conn.fetchval(
            "SELECT count(*) FROM pool.mega_alpha_input WHERE trade_date = ANY($1)",
            target_trade_dates,
        )
    else:
        c_input = 0

    c_tracking = await conn.fetchval(
        "SELECT count(*) FROM pool.mega_alpha_tracking WHERE trade_date = ANY($1)",
        target_session_dates,
    )
    c_cusum = await conn.fetchval(
        "SELECT count(*) FROM pool.alpha_cusum WHERE trade_date = ANY($1)",
        target_session_dates,
    )
    c_ranking = await conn.fetchval(
        "SELECT count(*) FROM pool.alpha_ranking WHERE session_d = ANY($1)",
        target_session_dates,
    )
    c_weight_null = await conn.fetchval(
        "SELECT count(*) FROM pool.alpha_target WHERE trade_date = ANY($1) AND weight IS NOT NULL",
        target_trade_dates,
    )

    nights_info = []
    for r in night_rows:
        sd = r["session_d"]
        td = r["trade_date"]
        held = bool(r["held"])
        bid = await night_build_id(conn, sd)
        asof = await night_decision_time(conn, sd)
        iceberg_ok, iceberg_msg = verify_night_build(catalog, bid)
        nights_info.append(
            {
                "session_d": sd,
                "trade_date": td,
                "held": held,
                "build_id": bid,
                "asof": asof,
                "iceberg_ok": iceberg_ok,
                "iceberg_warning": None if iceberg_ok else iceberg_msg,
            }
        )

    spec = pool_spec()
    arl0 = float(spec.arl0_days)
    member_rows = await conn.fetch(
        """
        SELECT alpha_id, mu, sigma, mu0, sigma0, delta, h, admitted_on
          FROM pool.member
         WHERE mu IS NOT NULL
         ORDER BY alpha_id ASC
        """
    )

    member_updates = []
    for m in member_rows:
        aid = int(m["alpha_id"])
        delta = float(m["delta"])
        old_h = float(m["h"])
        new_h = cusum_threshold(delta, arl0)
        member_updates.append(
            {
                "alpha_id": aid,
                "delta": delta,
                "old_h": old_h,
                "new_h": new_h,
            }
        )

    plan = {
        "session_dates": [d.isoformat() for d in target_session_dates],
        "trade_dates": [d.isoformat() for d in target_trade_dates],
        "deletion_counts": {
            "mega_alpha_run": int(c_run or 0),
            "mega_alpha_target": int(c_target or 0),
            "mega_alpha_input": int(c_input or 0),
            "mega_alpha_tracking": int(c_tracking or 0),
            "alpha_cusum": int(c_cusum or 0),
            "alpha_ranking": int(c_ranking or 0),
            "alpha_target_weight_null": int(c_weight_null or 0),
        },
        "nights": [
            {
                "session_d": n["session_d"].isoformat(),
                "trade_date": n["trade_date"].isoformat(),
                "held": n["held"],
                "build_id": n["build_id"],
                "asof": n["asof"].isoformat() if n["asof"] else None,
                "iceberg_ok": n["iceberg_ok"],
                "iceberg_warning": n["iceberg_warning"],
            }
            for n in nights_info
        ],
        "member_h_updates": [
            {
                "alpha_id": m["alpha_id"],
                "delta": m["delta"],
                "old_h": m["old_h"],
                "new_h": m["new_h"],
            }
            for m in member_updates
        ],
    }

    token = compute_token(plan)
    return plan, token


def compute_token(plan: dict[str, Any]) -> str:
    canonical = {
        "deletion_counts": plan["deletion_counts"],
        "member_h_updates": sorted(plan["member_h_updates"], key=lambda x: x["alpha_id"]),
        "nights": sorted(plan["nights"], key=lambda x: x["session_d"]),
        "session_dates": sorted(plan["session_dates"]),
        "trade_dates": sorted(plan["trade_dates"]),
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def format_plan(plan: dict[str, Any], token: str) -> str:
    lines: list[str] = []
    lines.append("=" * 80)
    lines.append("KẾ HOẠCH TÍNH LẠI CÁC ĐÊM POOL LỊCH SỬ (TASK B11 / B15, P12)")
    lines.append("=" * 80)

    lines.append("\n1. CÁC ĐÊM THỰC HIỆN:")
    lines.append(f"{'Session D':<12} {'Trade Date':<12} {'Held':<6} {'Build ID':<24} {'Iceberg':<10} {'As-of Time'}")
    lines.append("-" * 80)
    iceberg_warnings: list[str] = []
    for n in plan["nights"]:
        sd = n["session_d"]
        td = n["trade_date"]
        held = "YES" if n["held"] else "no"
        bid = n["build_id"] or "NULL"
        asof = n["asof"] or "NULL"
        ib_status = "OK" if n["iceberg_ok"] else "CẢNH BÁO"
        if not n["iceberg_ok"]:
            iceberg_warnings.append(f"  * Session {sd}: {n['iceberg_warning']}")
        lines.append(f"{sd:<12} {td:<12} {held:<6} {bid:<24} {ib_status:<10} {asof}")

    if iceberg_warnings:
        lines.append("\n  [!] CẢNH BÁO XÁC MINH ICEBERG:")
        for w in iceberg_warnings:
            lines.append(w)

    lines.append("\n2. SỐ DÒNG DỰ KIẾN XOÁ / CẬP NHẬT:")
    counts = plan["deletion_counts"]
    lines.append(f"  - pool.mega_alpha_run:        {counts['mega_alpha_run']:>6} dòng sẽ xoá")
    lines.append(f"    (kèm mega_alpha_target):     {counts['mega_alpha_target']:>6} dòng sẽ xoá")
    lines.append(f"    (kèm mega_alpha_input):      {counts['mega_alpha_input']:>6} dòng sẽ xoá")
    lines.append(f"  - pool.mega_alpha_tracking:   {counts['mega_alpha_tracking']:>6} dòng sẽ xoá")
    lines.append(f"  - pool.alpha_cusum:           {counts['alpha_cusum']:>6} dòng sẽ xoá")
    lines.append(f"  - pool.alpha_ranking:         {counts['alpha_ranking']:>6} dòng sẽ xoá")
    lines.append(f"  - pool.alpha_target.weight:   {counts['alpha_target_weight_null']:>6} dòng sẽ đặt về NULL (giữ holdings)")

    lines.append("\n3. CẬP NHẬT NGƯỠNG CUSUM h CỦA TỪNG MEMBER:")
    lines.append(f"{'Alpha ID':<10} {'delta':<12} {'h (cũ)':<14} {'h (mới)':<14} {'Độ lệch (diff)'}")
    lines.append("-" * 65)
    for m in plan["member_h_updates"]:
        aid = m["alpha_id"]
        delta = m["delta"]
        old_h = m["old_h"]
        new_h = m["new_h"]
        diff = new_h - old_h
        lines.append(f"{aid:<10} {delta:<12.6f} {old_h:<14.6f} {new_h:<14.6f} {diff:+.6f}")

    lines.append("\n" + "=" * 80)
    lines.append(f"CONFIRM TOKEN: {token}")
    lines.append("=" * 80)
    lines.append("\nĐể thực thi kế hoạch này trên DB (Step 5), chạy lệnh:")
    lines.append(f"PYTHONPATH=packages:apps/worker .venv-worker/bin/python scripts/dev/pool_rerun_nights.py --execute --confirm-token {token}")
    lines.append("=" * 80)
    return "\n".join(lines)


async def execute_rerun(
    conn: Any,
    plan: dict[str, Any],
    token: str,
    confirm_token: str,
    *,
    catalog: Any | None = None,
    trading_days: list[dt.date] | None = None,
    loader: Any | None = None,
) -> dict[str, Any]:
    if not confirm_token:
        raise ValueError("Chế độ --execute yêu cầu --confirm-token <token>.")

    if confirm_token != token:
        raise ValueError(
            f"Token xác nhận không khớp kế hoạch hiện tại. Mong đợi: {token}, nhận: {confirm_token}"
        )

    missing = [
        t for t in ("mega_alpha_input", "stop_param_history")
        if not await conn.fetchval(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = 'pool' AND table_name = $1", t,
        )
    ]
    if missing:
        raise ValueError(
            f"Chưa áp migration infra/postgres/migrations/2026-11-18-audit-fixes.sql (thiếu pool.{', pool.'.join(missing)})."
        )

    target_sessions = [dt.date.fromisoformat(d) for d in plan["session_dates"]]
    target_trades = [dt.date.fromisoformat(d) for d in plan["trade_dates"]]

    logger.info(
        "pool_rerun.execute_start",
        sessions=plan["session_dates"],
        trades=plan["trade_dates"],
    )

    async with conn.transaction():
        has_mega_input = await conn.fetchval(
            """
            SELECT 1 FROM information_schema.tables
             WHERE table_schema = 'pool' AND table_name = 'mega_alpha_input'
            """
        )
        if has_mega_input:
            await conn.execute(
                "DELETE FROM pool.mega_alpha_input WHERE trade_date = ANY($1)",
                target_trades,
            )

        await conn.execute(
            "DELETE FROM pool.mega_alpha_target WHERE trade_date = ANY($1)",
            target_trades,
        )
        await conn.execute(
            "DELETE FROM pool.mega_alpha_run WHERE trade_date = ANY($1)",
            target_trades,
        )
        await conn.execute(
            "DELETE FROM pool.mega_alpha_tracking WHERE trade_date = ANY($1)",
            target_sessions,
        )
        await conn.execute(
            "DELETE FROM pool.alpha_cusum WHERE trade_date = ANY($1)",
            target_sessions,
        )
        await conn.execute(
            "DELETE FROM pool.alpha_ranking WHERE session_d = ANY($1)",
            target_sessions,
        )
        await conn.execute(
            "UPDATE pool.alpha_target SET weight = NULL WHERE trade_date = ANY($1)",
            target_trades,
        )

        logger.info("pool_rerun.tables_cleared")

        for m_info in plan["member_h_updates"]:
            aid = int(m_info["alpha_id"])
            new_h = float(m_info["new_h"])
            row = await conn.fetchrow(
                """
                SELECT mu, sigma, tuw_alpha, beta, mu0, sigma0, delta, h, use_residual, admitted_on
                  FROM pool.member
                 WHERE alpha_id = $1
                """,
                aid,
            )
            if row is not None:
                new_p = StopParams(
                    mu=float(row["mu"]),
                    sigma=float(row["sigma"]),
                    tuw_alpha=float(row["tuw_alpha"]) if row["tuw_alpha"] is not None else 0.0,
                    beta=float(row["beta"]) if row["beta"] is not None else 0.0,
                    mu0=float(row["mu0"]),
                    sigma0=float(row["sigma0"]),
                    delta=float(row["delta"]),
                    h=new_h,
                    use_residual=bool(row["use_residual"]),
                )
                await write_stop_params(conn, aid, new_p, row["admitted_on"])

        logger.info("pool_rerun.member_h_updated", count=len(plan["member_h_updates"]))

        executed_nights = []
        for night in plan["nights"]:
            session_d = dt.date.fromisoformat(night["session_d"])
            trade_date = dt.date.fromisoformat(night["trade_date"])
            held = bool(night["held"])
            build_id = night["build_id"]

            logger.info(
                "pool_rerun.night_step_start",
                session_d=str(session_d),
                trade_date=str(trade_date),
                held=held,
                build_id=build_id,
            )

            pnl_ok = await run_mega_pnl(
                conn,
                session_d,
                data_build_id=build_id,
                loader=loader,
            )

            stop_res = await run_pool_stop(conn, session_d, data_build_id=build_id)

            mega_res = None
            if not held:
                mega_res = await run_mega_alpha(
                    conn,
                    trade_date,
                    data_build_id=build_id,
                    trading_days=trading_days,
                )

            rank_code = await _run_rank_conn(
                conn,
                session_d,
                trading_days=trading_days,
            )

            executed_nights.append(
                {
                    "session_d": str(session_d),
                    "trade_date": str(trade_date),
                    "pnl_ok": pnl_ok,
                    "stop_res": stop_res,
                    "mega_res": mega_res,
                    "rank_code": rank_code,
                }
            )

        logger.info("pool_rerun.execute_completed", executed_nights=len(executed_nights))

    return {
        "status": "success",
        "token": token,
        "nights_executed": executed_nights,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        default=False,
        help="Lập kế hoạch và in token xác nhận (chế độ mặc định nếu không có --execute).",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        default=False,
        help="Thực thi xoá và chạy lại các đêm pool theo kế hoạch.",
    )
    parser.add_argument(
        "--confirm-token",
        type=str,
        default="",
        help="Token xác nhận nhận được từ --plan, bắt buộc khi chạy --execute.",
    )
    parser.add_argument(
        "--session-dates",
        nargs="*",
        type=str,
        default=None,
        help="Danh sách session_d cụ thể cần chạy lại (YYYY-MM-DD ...). Mặc định là toàn bộ đêm closed.",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default="",
        help="DSN Postgres tuỳ chỉnh (mặc định lấy từ DATABASE_URL hoặc cấu hình worker).",
    )
    return parser.parse_args(argv)


async def async_main(args: argparse.Namespace) -> int:
    ensure_pyiceberg_env()

    db_url = args.database_url or os.getenv("DATABASE_URL")
    if not db_url and os.getenv("OLTP_TEST_DB"):
        db_url = f"postgresql://alpha:alpha_password@localhost:5432/{os.getenv('OLTP_TEST_DB')}"
    if not db_url:
        db_url = settings.database_url

    pool = await create_pool(db_url, SEARCH_PATH)
    set_pool(pool)

    try:
        from pyiceberg.catalog import load_catalog

        catalog = load_catalog("default")
    except Exception as exc:
        logger.warning("pool_rerun.catalog_load_warning", error=str(exc))
        catalog = None

    session_dates = None
    if args.session_dates:
        session_dates = [dt.date.fromisoformat(s) for s in args.session_dates]

    try:
        async with get_conn() as conn:
            plan, token = await build_plan(
                conn,
                catalog=catalog,
                session_dates=session_dates,
            )

            if not args.execute:
                print(format_plan(plan, token))
                return 0

            print(f"Đang thực thi tính lại pool với confirm-token: {args.confirm_token}")
            res = await execute_rerun(
                conn,
                plan,
                token,
                args.confirm_token,
                catalog=catalog,
            )
            print("Thực thi hoàn tất thành công!")
            print(json.dumps(res, indent=2, default=str))
            return 0
    finally:
        await pool.close()


def main() -> None:
    args = parse_args()
    exit_code = asyncio.run(async_main(args))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
