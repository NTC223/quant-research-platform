from __future__ import annotations


async def close_db() -> None:
    from app.db.pool import get_pool

    await get_pool().close()
