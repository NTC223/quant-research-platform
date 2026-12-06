from __future__ import annotations

EXPECTED_TABLES = frozenset({
    "research.alpha", "research.alpha_tag", "research.alpha_runs", "research.alpha_health",
    "research.run_result", "research.self_correlation_check", "research.alpha_submission",
    "pool.member", "pool.night", "pool.alpha_target", "pool.alpha_ranking", "pool.alpha_tracking",
})

_QUERY = """
select n.nspname || '.' || c.relname as table_name
from pg_class c
join pg_namespace n on n.oid = c.relnamespace
where n.nspname in ('research', 'pool')
  and c.relkind in ('r', 'p')
  and not c.relispartition
"""


class SchemaMismatch(RuntimeError):
    pass


async def verify_schema(conn) -> None:
    rows = await conn.fetch(_QUERY)
    present = {r["table_name"] for r in rows}
    missing = sorted(EXPECTED_TABLES - present)
    if missing:
        raise SchemaMismatch(
            "schema research/pool thiếu " + str(len(missing)) + " bảng: "
            + ", ".join(missing)
            + ". Chạy infra/postgres/init/research/00_init_all.sql; app KHÔNG tự tạo bảng."
        )
