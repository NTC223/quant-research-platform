import os
import pytest_asyncio

from app.db.pool import SEARCH_PATH, create_pool

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test_spec1")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"


@pytest_asyncio.fixture
async def conn():
    pool = await create_pool(DSN, SEARCH_PATH)
    async with pool.acquire() as c:
        tx = c.transaction()
        await tx.start()
        try:
            yield c
        finally:
            await tx.rollback()
    await pool.close()
