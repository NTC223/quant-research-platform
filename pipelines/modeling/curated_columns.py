from __future__ import annotations

CURATED_SCHEMA = "curated"


def read_curated_columns(names: list[str]) -> dict[str, set[str]]:
    if not names:
        return {}

    from pyiceberg.catalog import load_catalog
    from pyiceberg.exceptions import NoSuchTableError

    catalog = load_catalog("default")
    result: dict[str, set[str]] = {}
    for name in names:
        try:
            table = catalog.load_table(f"{CURATED_SCHEMA}.{name}")
        except NoSuchTableError:
            result[name] = set()
            continue
        result[name] = {f.name for f in table.schema().fields}
    return result
