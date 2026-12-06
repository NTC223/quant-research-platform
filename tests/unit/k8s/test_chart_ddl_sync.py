from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "infra/postgres/init/research"
CHART = ROOT / "k8s/charts/platform/files/research"
SCHEMA_FILE = "01_schema.sql"
KEYCLOAK_STATEMENT = "CREATE SCHEMA IF NOT EXISTS keycloak;"
CONFIGMAP_LIMIT_BYTES = 1024 * 1024


def _sql_files(root: Path) -> list[str]:
    return sorted(
        p.relative_to(root).as_posix()
        for pattern in ("*.sql", "seeds/*.sql")
        for p in root.glob(pattern)
    )


def test_chart_has_every_source_file():
    assert _sql_files(CHART) == _sql_files(SOURCE)


@pytest.mark.parametrize("name", [n for n in _sql_files(SOURCE) if n != SCHEMA_FILE])
def test_chart_file_matches_source(name):
    chart_file = CHART / name
    assert chart_file.exists(), f"chart thiếu {name}"
    assert chart_file.read_text() == (SOURCE / name).read_text(), f"chart lệch nguồn: {name}"


def test_schema_file_is_source_plus_keycloak_block():
    chart_lines = (CHART / SCHEMA_FILE).read_text().splitlines()
    source_lines = (SOURCE / SCHEMA_FILE).read_text().splitlines()
    assert KEYCLOAK_STATEMENT in chart_lines
    remaining = iter(chart_lines)
    assert all(line in remaining for line in source_lines), "01_schema.sql của chart mất nội dung của nguồn"


def test_chart_ddl_fits_in_configmap():
    total = sum((CHART / name).stat().st_size for name in _sql_files(CHART))
    assert total < CONFIGMAP_LIMIT_BYTES
