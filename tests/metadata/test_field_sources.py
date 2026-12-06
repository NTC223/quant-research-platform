from pathlib import Path
import yaml
from alpha_dsl.yaml_catalog import load_catalog_dir

SOURCES = Path(__file__).resolve().parents[2] / "configs" / "curated" / "field_sources.yaml"
FIELDS_DIR = Path(__file__).resolve().parents[2] / "configs" / "fields"


def _load():
    return yaml.safe_load(SOURCES.read_text(encoding="utf-8"))["fields"]


def test_every_in_scope_catalog_field_has_an_entry():
    entries = {e["field"] for e in _load()}
    catalog = load_catalog_dir(FIELDS_DIR)
    in_scope = {s.name for s in catalog.specs().values()}
    assert in_scope - entries == set(), f"field chưa khai nguồn: {in_scope - entries}"
    assert len(entries) == 209, f"Kỳ vọng 209 fields, nhận được {len(entries)}"


def test_passthrough_entries_point_at_columns_that_exist(trino_cursor):
    for e in _load():
        if e["kind"] != "passthrough":
            continue
        trino_cursor.execute(
            "select count(*) from lakehouse.information_schema.columns "
            "where table_schema = 'standardize' and table_name = ? and column_name = ?",
            (e["model"], e["column"]))
        assert trino_cursor.fetchone()[0] == 1, \
            f"{e['field']} trỏ vào {e['model']}.{e['column']} không tồn tại"
