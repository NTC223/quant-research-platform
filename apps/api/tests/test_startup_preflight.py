from pathlib import Path

import pytest

from app.db.preflight import SchemaMismatch, verify_schema


class MissingTablesConn:
    async def fetch(self, *_a):
        return [{"table_name": "users"}]


@pytest.mark.asyncio
async def test_startup_refuses_to_run_on_incomplete_schema():
    with pytest.raises(SchemaMismatch) as err:
        await verify_schema(MissingTablesConn())
    assert "KHÔNG tự tạo bảng" in str(err.value)


def test_main_no_longer_calls_init_db():
    main_py = Path(__file__).parent.parent / "app" / "main.py"
    src = main_py.read_text()
    assert "init_db" not in src
    assert "create_all" not in src
