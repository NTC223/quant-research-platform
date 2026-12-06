from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import time
from typing import Any, Callable
import uuid

VN_TZ = dt.timezone(dt.timedelta(hours=7))

QUIET_HOURS_START = dt.time(18, 45)
QUIET_HOURS_END = dt.time(8, 0)


def get_db_dsn() -> str:
    dsn = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_DSN") or os.environ.get("DB_DSN")
    if not dsn:
        raise ValueError("Missing database DSN in environment (e.g. DATABASE_URL or POSTGRES_DSN)")
    return dsn


def should_stop_for_night_slot(
    now: dt.datetime | None = None,
    cutoff_minutes: int | None = None,
    quiet_start: dt.time = QUIET_HOURS_START,
    quiet_end: dt.time = QUIET_HOURS_END,
) -> bool:
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)

    now_vn = now.astimezone(VN_TZ)
    t = now_vn.time()

    if quiet_start <= quiet_end:
        return quiet_start <= t < quiet_end
    return t >= quiet_start or t < quiet_end


def extract_artifact(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return None
    if not isinstance(raw, dict):
        return None
    if raw.get("is_valid") is False:
        return None

    if "artifact" in raw:
        inner = raw.get("artifact")
        if isinstance(inner, dict) and inner.get("dsl_version"):
            return inner
        return None

    if raw.get("dsl_version"):
        return raw

    return None


def is_version_already_resimulated(runs: list[dict[str, Any]]) -> bool:
    for r in runs:
        if r.get("trigger_type") != "rule_resim" and not r.get("rule_resim"):
            continue
        if r.get("status") != "success":
            continue
        v = r.get("portfolio_rule_version")
        if v is None and isinstance(r.get("settings_resolved"), dict):
            v = r["settings_resolved"].get("portfolio_rule_version")
        if str(v) == "2":
            return True
    return False


def select_versions_to_resim(
    candidates: list[dict[str, Any]],
    statuses: list[str] | set[str] | None = None,
    alpha_ids: list[int] | set[int] | None = None,
    completed_vids: set[int] | None = None,
) -> list[dict[str, Any]]:
    allowed_statuses = set(statuses) if statuses is not None else None
    allowed_vids = set(alpha_ids) if alpha_ids is not None else None
    completed = completed_vids or set()

    selected = []
    for c in candidates:
        vid = c.get("id") if c.get("id") is not None else c.get("alpha_id")
        if vid is None:
            continue
        if completed and vid in completed:
            continue
        if allowed_statuses is not None and c.get("status") not in allowed_statuses:
            continue
        if allowed_vids is not None and vid not in allowed_vids:
            continue

        latest_run = c.get("latest_is_run")
        if latest_run is None and c.get("old_run_id") is None:
            continue
        if latest_run is not None:
            st = latest_run.get("status", "success")
            tr = latest_run.get("trigger_type", "manual")
            if st != "success" or tr != "manual":
                continue

        if "runs" in c and is_version_already_resimulated(c["runs"]):
            continue

        selected.append(c)

    return selected


def should_publish_self_correlation(status: str, is_gate_pass: bool | None) -> bool:
    return status == "success" and bool(is_gate_pass)


def build_simulation_created_event(
    simulation_id: int | str,
    alpha_id: int,
    user_id: int,
    universe: str,
    start_date: str | dt.date,
    end_date: str | dt.date,
    settings: dict[str, Any],
    raw_code: str | None = None,
    artifact: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "event_type": "simulation.created",
        "simulation_id": str(simulation_id),
        "data": {
            "alpha_id": alpha_id,
            "artifact": artifact,
            "raw_code": raw_code,
            "user_id": user_id,
            "universe": universe,
            "start_date": start_date.isoformat() if hasattr(start_date, "isoformat") else str(start_date),
            "end_date": end_date.isoformat() if hasattr(end_date, "isoformat") else str(end_date),
            "settings": settings,
        },
    }


def build_self_correlation_event(
    run_id: int,
    alpha_id: int,
    user_id: int,
    sharpe: float | None,
    universe: str,
    anchor_date: str | dt.date | None,
    commit: bool = True,
    request_id: str | None = None,
) -> dict[str, Any]:
    if request_id is None:
        request_id = str(uuid.uuid4())
    anchor_str = anchor_date.isoformat() if hasattr(anchor_date, "isoformat") else (
        str(anchor_date) if anchor_date is not None else None
    )
    return {
        "event_type": "self_correlation.requested",
        "run_id": int(run_id),
        "alpha_id": int(alpha_id),
        "commit": commit,
        "request_id": request_id,
        "requested_by": int(user_id),
        "candidate": {
            "sharpe": float(sharpe) if sharpe is not None else None,
            "universe": universe,
            "anchor_date": anchor_str,
        },
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
    }


def dispatch_batch(
    batch: list[dict[str, Any]],
    db_client: Any,
    kafka_client: Any,
    dry_run: bool = False,
    poll_interval_seconds: float = 5.0,
    max_wait_seconds: float = 600.0,
) -> list[dict[str, Any]]:
    out = []
    if dry_run:
        for item in batch:
            vid = item.get("id") if item.get("id") is not None else item.get("alpha_id")
            old_run = item.get("latest_is_run") or {}
            old_run_id = old_run.get("id") or item.get("old_run_id")
            raw_param = item.get("parameters") if item.get("parameters") is not None else item.get("artifact")
            artifact = extract_artifact(raw_param)
            if artifact is None:
                out.append({
                    "alpha_id": vid,
                    "old_run_id": old_run_id,
                    "new_run_id": None,
                    "status": "invalid_artifact",
                })
                continue
            out.append({
                "alpha_id": vid,
                "old_run_id": old_run_id,
                "new_run_id": f"dry-{vid}",
                "status": "dry_run",
            })
        return out

    run_meta = []
    for item in batch:
        vid = item.get("id") if item.get("id") is not None else item.get("alpha_id")
        old_run = item.get("latest_is_run") or {}
        old_run_id = old_run.get("id") or item.get("old_run_id")
        raw_code = item.get("raw_code") or item.get("description")
        raw_param = item.get("parameters") if item.get("parameters") is not None else item.get("artifact")
        artifact = extract_artifact(raw_param)

        if artifact is None:
            out.append({
                "alpha_id": vid,
                "old_run_id": old_run_id,
                "new_run_id": None,
                "status": "invalid_artifact",
            })
            continue

        new_run_id = db_client.create_resim_run(
            alpha_id=vid,
            universe=old_run.get("universe"),
            backtest_start_date=old_run.get("backtest_start_date"),
            backtest_end_date=old_run.get("backtest_end_date"),
            settings=old_run.get("settings") or {},
            trigger_type="rule_resim",
            old_run_id=old_run_id,
        )

        event = build_simulation_created_event(
            simulation_id=new_run_id,
            alpha_id=item["alpha_id"],
            user_id=item["user_id"],
            universe=old_run.get("universe"),
            start_date=old_run.get("backtest_start_date"),
            end_date=old_run.get("backtest_end_date"),
            settings=old_run.get("settings") or {},
            raw_code=raw_code,
            artifact=artifact,
        )
        kafka_client.publish(
            topic="simulation.jobs.created",
            key=str(new_run_id),
            value=event,
        )

        run_meta.append({
            "alpha_id": vid,
            "old_run_id": old_run_id,
            "new_run_id": new_run_id,
            "user_id": item["user_id"],
            "universe": old_run.get("universe"),
        })

    if not run_meta:
        return out

    new_run_ids = [m["new_run_id"] for m in run_meta]

    start_time = time.time()
    final_statuses: dict[int, str] = {}
    while True:
        statuses = db_client.get_run_statuses(new_run_ids)
        final_statuses = statuses
        still_running = any(st in ("queued", "running") for st in statuses.values())
        if not still_running:
            break
        if time.time() - start_time > max_wait_seconds:
            break
        time.sleep(poll_interval_seconds)

    gate_results = db_client.get_run_gate_results(new_run_ids)
    for m in run_meta:
        rid = m["new_run_id"]
        status = final_statuses.get(rid, "running")
        g_info = gate_results.get(rid, {})
        is_gate_pass = g_info.get("is_gate_pass")

        if should_publish_self_correlation(status, is_gate_pass):
            sc_event = build_self_correlation_event(
                run_id=rid,
                alpha_id=m["alpha_id"],
                user_id=g_info.get("user_id", m["user_id"]),
                sharpe=g_info.get("sharpe"),
                universe=g_info.get("universe", m["universe"]),
                anchor_date=g_info.get("anchor_date"),
                commit=True,
            )
            kafka_client.publish(
                topic="simulation.self_correlation.jobs",
                key=str(rid),
                value=sc_event,
            )

        out.append({
            "alpha_id": m["alpha_id"],
            "old_run_id": m["old_run_id"],
            "new_run_id": rid,
            "status": status,
        })

    return out


def run_resim_workflow(
    candidates: list[dict[str, Any]],
    statuses: list[str] | None = None,
    alpha_ids: list[int] | None = None,
    completed_vids: set[int] | None = None,
    limit: int | None = None,
    batch_size: int = 10,
    dry_run: bool = False,
    db_client: Any = None,
    kafka_client: Any = None,
    output_jsonl_path: str = "rule_resim.jsonl",
    now_fn: Callable[[], dt.datetime] | None = None,
    poll_interval_seconds: float = 5.0,
    max_wait_seconds: float = 600.0,
) -> list[dict[str, Any]]:
    selected = select_versions_to_resim(
        candidates=candidates,
        statuses=statuses,
        alpha_ids=alpha_ids,
        completed_vids=completed_vids,
    )
    if limit is not None:
        selected = selected[:limit]

    all_results = []
    output_path = Path(output_jsonl_path)

    for i in range(0, len(selected), batch_size):
        current_time = now_fn() if now_fn is not None else dt.datetime.now(dt.timezone.utc)
        if should_stop_for_night_slot(current_time):
            print(f"Dừng phát job: còn ít hơn 30 phút tới slot đêm 19:15 UTC+7 hoặc đang trong slot đêm (hiện tại: {current_time}).")
            break

        batch = selected[i : i + batch_size]
        batch_results = dispatch_batch(
            batch=batch,
            db_client=db_client,
            kafka_client=kafka_client,
            dry_run=dry_run,
            poll_interval_seconds=poll_interval_seconds,
            max_wait_seconds=max_wait_seconds,
        )
        all_results.extend(batch_results)

        with open(output_path, "a" if output_path.exists() else "w", encoding="utf-8") as f:
            for r in batch_results:
                f.write(json.dumps(r) + "\n")

        has_hanging = any(r.get("status") in ("queued", "running") for r in batch_results)
        if has_hanging:
            print("Lô có run còn treo sau khi hết thời gian chờ, dừng phát các lô tiếp theo.")
            break

    return all_results


def parse_args(args: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Simulate lại hàng loạt alpha theo quy tắc danh mục mới.")
    parser.add_argument(
        "--statuses",
        type=str,
        default="simulated,live",
        help="Danh sách status của alpha_version cần chạy (phân tách bởi dấu phẩy, mặc định: simulated,live)",
    )
    parser.add_argument(
        "--versions",
        type=str,
        default=None,
        help="Danh sách version ID cụ thể cần chạy (phân tách bởi dấu phẩy, vd: 1,2,3)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Giới hạn số lượng version chạy",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=20,
        help="Kích thước mỗi lô chạy (mặc định: 20)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chạy thử không ghi DB và không phát Kafka",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="rule_resim.jsonl",
        help="File kết quả jsonl (mặc định: rule_resim.jsonl)",
    )
    return parser.parse_args(args)


class RealDbClient:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self._conn = None

    def connect(self):
        import psycopg2
        import psycopg2.extras
        self._conn = psycopg2.connect(self.dsn)
        self._conn.autocommit = True

    def fetch_candidates(self, statuses: list[str] | None = None, alpha_ids: list[int] | None = None) -> list[dict[str, Any]]:
        import psycopg2.extras
        with self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SET search_path = research, public;")
            query = """
                SELECT a.id, ast.state AS status, a.id AS alpha_id, a.user_id, a.expression AS raw_code,
                       a.compiled_artifact AS parameters, a.compiled_artifact AS artifact,
                       a.settings,
                       r.id AS old_run_id, r.anchor_date
                FROM research.alpha a
                LEFT JOIN research.alpha_state ast ON ast.alpha_id = a.id
                JOIN LATERAL (
                    SELECT r.id, r.anchor_date
                    FROM alpha_runs r
                    WHERE r.alpha_id = a.id
                      AND r.trigger_type = 'manual'
                      AND r.status = 'success'
                    ORDER BY r.created_at DESC, r.id DESC
                    LIMIT 1
                ) r ON TRUE
                WHERE 1=1
            """
            params: list[Any] = []
            if statuses:
                query += " AND ast.state = ANY(%s)"
                params.append(statuses)
            if alpha_ids:
                query += " AND a.id = ANY(%s)"
                params.append(alpha_ids)
            query += " ORDER BY a.id;"
            cur.execute(query, params)
            rows = [dict(r) for r in cur.fetchall()]
            for row in rows:
                settings_val = row.get("settings")
                if isinstance(settings_val, str):
                    try:
                        settings_val = json.loads(settings_val)
                    except Exception:
                        settings_val = {}
                row["latest_is_run"] = {
                    "id": row["old_run_id"],
                    "universe": (settings_val or {}).get("universe", "TOP3000"),
                    "anchor_date": row["anchor_date"],
                    "settings": settings_val,
                    "status": "success",
                    "trigger_type": "manual",
                }
            return rows

    def get_completed_rule_v2_alpha_ids(self) -> set[int]:
        with self._conn.cursor() as cur:
            cur.execute("SET search_path = research, public;")
            cur.execute("""
                SELECT DISTINCT r.alpha_id
                FROM alpha_runs r
                WHERE r.trigger_type = 'rule_resim'
                  AND r.status = 'success'
                  AND r.portfolio_rule_version = '2'
            """)
            return {row[0] for row in cur.fetchall()}

    def create_resim_run(self, **kwargs) -> int:
        old_run_id = kwargs.get("old_run_id")
        target_id = kwargs.get("alpha_id")
        with self._conn.cursor() as cur:
            cur.execute("SET search_path = research, public;")
            if old_run_id:
                cur.execute("""
                    INSERT INTO alpha_runs(
                        alpha_id, trigger_type, status, portfolio_rule_version, anchor_date
                    )
                    SELECT alpha_id, 'rule_resim', 'queued', '2', anchor_date
                    FROM alpha_runs WHERE id = %s RETURNING id;
                """, (old_run_id,))
            else:
                cur.execute("""
                    INSERT INTO alpha_runs(
                        alpha_id, trigger_type, status, portfolio_rule_version, anchor_date
                    )
                    VALUES (%s, 'rule_resim', 'queued', '2', %s)
                    RETURNING id;
                """, (
                    target_id, kwargs.get("anchor_date"),
                ))
            return cur.fetchone()[0]

    def get_run_statuses(self, run_ids: list[int]) -> dict[int, str]:
        if not run_ids:
            return {}
        with self._conn.cursor() as cur:
            cur.execute("SET search_path = research, pool, auth, community, public;")
            cur.execute("SELECT id, status FROM alpha_runs WHERE id = ANY(%s);", (run_ids,))
            return {row[0]: row[1] for row in cur.fetchall()}

    def get_run_gate_results(self, run_ids: list[int]) -> dict[int, dict[str, Any]]:
        if not run_ids:
            return {}
        import psycopg2.extras
        with self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SET search_path = research, pool, auth, community, public;")
            cur.execute("""
                SELECT rr.run_id,
                       (
                         CASE
                           WHEN rr.is_gate IS NULL THEN false
                           WHEN jsonb_typeof(rr.is_gate) = 'array' THEN
                             NOT EXISTS (SELECT 1 FROM jsonb_array_elements(rr.is_gate) elem WHERE elem->>'status' = 'FAIL')
                           WHEN jsonb_typeof(rr.is_gate) = 'object' THEN
                             NOT EXISTS (SELECT 1 FROM jsonb_each(rr.is_gate) elem WHERE elem.value->>'status' = 'FAIL')
                           ELSE false
                         END
                       ) AS is_gate_pass,
                       rr.sharpe, r.anchor_date,
                       a.settings->>'universe' AS universe, r.alpha_id AS alpha_id, a.user_id
                FROM run_result rr
                JOIN alpha_runs r ON r.id = rr.run_id
                JOIN research.alpha a ON a.id = r.alpha_id
                WHERE rr.run_id = ANY(%s);
            """, (run_ids,))
            return {row["run_id"]: dict(row) for row in cur.fetchall()}

    def close(self):
        if self._conn:
            self._conn.close()


class RealKafkaClient:
    def __init__(self, bootstrap_servers: str = "localhost:9092"):
        self.bootstrap_servers = bootstrap_servers

    def publish(self, topic: str, key: str, value: dict[str, Any]) -> None:
        import subprocess
        msg_str = f"{key}|{json.dumps(value, default=str)}\n"
        subprocess.run(
            [
                "docker", "exec", "-i", "kafka", "/opt/kafka/bin/kafka-console-producer.sh",
                "--bootstrap-server", self.bootstrap_servers,
                "--topic", topic,
                "--property", "parse.key=true",
                "--property", "key.separator=|",
            ],
            input=msg_str,
            text=True,
            capture_output=True,
            check=True,
        )


def main() -> None:
    args = parse_args()
    statuses = [s.strip() for s in args.statuses.split(",") if s.strip()] if args.statuses else None
    alpha_ids = [int(v.strip()) for v in args.versions.split(",") if v.strip()] if args.versions else None

    dsn = get_db_dsn()
    db_client = RealDbClient(dsn)
    db_client.connect()

    kafka_bootstrap = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    kafka_client = RealKafkaClient(kafka_bootstrap) if not args.dry_run else None

    try:
        candidates = db_client.fetch_candidates(statuses=statuses, alpha_ids=alpha_ids)
        completed_vids = db_client.get_completed_rule_v2_alpha_ids()

        print(f"Tìm thấy {len(candidates)} candidate version(s), {len(completed_vids)} version đã hoàn thành v2.")

        results = run_resim_workflow(
            candidates=candidates,
            statuses=statuses,
            alpha_ids=alpha_ids,
            completed_vids=completed_vids,
            limit=args.limit,
            batch_size=args.batch_size,
            dry_run=args.dry_run,
            db_client=db_client,
            kafka_client=kafka_client,
            output_jsonl_path=args.output,
        )
        print(f"Hoàn thành xử lý {len(results)} version(s). Ghi vào {args.output}.")
    finally:
        db_client.close()


if __name__ == "__main__":
    main()
