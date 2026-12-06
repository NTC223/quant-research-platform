import re

import pytest

from app.db.preflight import EXPECTED_TABLES, SchemaMismatch, verify_schema


class FakeConn:
    def __init__(self, tables):
        self._tables = tables

    async def fetch(self, *_args):
        return [{"table_name": t} for t in self._tables]


@pytest.mark.asyncio
async def test_passes_when_all_tables_present():
    await verify_schema(FakeConn(EXPECTED_TABLES))


@pytest.mark.asyncio
async def test_fails_loud_naming_missing_tables():
    present = set(EXPECTED_TABLES) - {"research.run_result", "research.alpha_runs"}
    with pytest.raises(SchemaMismatch) as err:
        await verify_schema(FakeConn(present))
    assert "research.run_result" in str(err.value)
    assert "research.alpha_runs" in str(err.value)
    message = str(err.value)
    for still_present in present:
        assert not re.search(rf"\b{re.escape(still_present)}\b", message), (
            f"bảng '{still_present}' vẫn còn trong DB nhưng bị báo thiếu"
        )


def test_expected_tables_count():
    assert len(EXPECTED_TABLES) == 12
