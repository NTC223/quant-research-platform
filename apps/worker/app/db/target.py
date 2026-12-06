from __future__ import annotations

import json


async def latest_holdings(conn, alpha_id: int) -> dict[str, float]:
    row = await conn.fetchval(
        """
        SELECT holdings
        FROM pool.alpha_target
        WHERE alpha_id = $1
        ORDER BY trade_date DESC
        LIMIT 1
        """,
        alpha_id,
    )
    if not row:
        return {}
    if isinstance(row, str):
        row = json.loads(row)
    return {str(k): float(v) for k, v in row.items()}
