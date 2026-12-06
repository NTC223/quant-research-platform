from __future__ import annotations

import subprocess
import pytest

COMPOSE = [
    "docker", "compose", "--env-file", ".env",
    "-f", "infra/docker-compose.yml", "exec", "-T", "trino",
    "trino", "--output-format", "TSV", "--execute",
]


def _parse_cell(val: str):
    if val == "NULL" or val == "":
        return None
    try:
        return int(val)
    except ValueError:
        try:
            return float(val)
        except ValueError:
            return val


class TrinoCursorShim:
    def __init__(self) -> None:
        self._last_rows: list[list[object]] = []

    def execute(self, sql: str, params: tuple | list | None = None) -> None:
        if params:
            formatted_sql = sql
            for p in params:
                if isinstance(p, str):
                    quoted = "'" + p.replace("'", "''") + "'"
                elif p is None:
                    quoted = "NULL"
                else:
                    quoted = str(p)
                formatted_sql = formatted_sql.replace("?", quoted, 1)
        else:
            formatted_sql = sql

        out = subprocess.run(
            COMPOSE + [formatted_sql],
            capture_output=True,
            text=True,
            check=True,
        )
        lines = [
            [_parse_cell(cell) for cell in line.split("	")]
            for line in out.stdout.strip().splitlines()
            if line
        ]
        self._last_rows = lines

    def fetchone(self) -> list[object] | None:
        if not self._last_rows:
            return None
        return self._last_rows.pop(0)

    def fetchall(self) -> list[list[object]]:
        rows = self._last_rows
        self._last_rows = []
        return rows


@pytest.fixture
def trino_cursor():
    return TrinoCursorShim()
