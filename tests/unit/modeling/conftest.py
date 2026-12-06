from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

MARTS = [
    "curated.curated_fields_price_daily",
    "curated.curated_macro_daily",
    "curated.curated_universe_membership",
]

try:
    from pyiceberg.catalog import CommitTableResponse
    from pyiceberg.exceptions import NoSuchTableError
    from pyiceberg.io import load_file_io
    from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC
    from pyiceberg.schema import Schema
    from pyiceberg.table import Table
    from pyiceberg.table.metadata import new_table_metadata
    from pyiceberg.table.sorting import UNSORTED_SORT_ORDER
    from pyiceberg.table.update import update_table_metadata
    from pyiceberg.types import NestedField, StringType
except ImportError:
    NoSuchTableError = KeyError  # type: ignore[assignment,misc]


class _LocalCatalog:
    def __init__(self, warehouse: Path):
        self._warehouse = warehouse
        self._tables: dict[str, Any] = {}

    def create_table(self, identifier: str, schema: Any = None) -> Any:
        location = str(self._warehouse / identifier.replace(".", "/"))
        table_schema = schema or Schema(NestedField(1, "symbol", StringType(), required=False))
        metadata = new_table_metadata(
            schema=table_schema,
            partition_spec=UNPARTITIONED_PARTITION_SPEC,
            sort_order=UNSORTED_SORT_ORDER,
            location=location,
            properties={},
        )
        table = Table(
            identifier=tuple(identifier.split(".")),
            metadata=metadata,
            metadata_location=f"{location}/metadata/00000.metadata.json",
            io=load_file_io(properties={}, location=location),
            catalog=self,
        )
        self._tables[identifier] = table
        return table

    def supports_server_side_planning(self) -> bool:
        return False

    def table_name_from(self, identifier: str | tuple[str, ...]) -> str:
        return identifier[-1] if isinstance(identifier, tuple) else identifier.split(".")[-1]

    def load_table(self, identifier) -> Any:
        try:
            return self._tables[str(identifier)]
        except KeyError:
            raise NoSuchTableError(f"Table does not exist: {identifier}")

    def commit_table(self, table, requirements, updates) -> Any:
        for requirement in requirements:
            requirement.validate(table.metadata)
        return CommitTableResponse(
            metadata=update_table_metadata(table.metadata, updates),
            metadata_location=table.metadata_location,
        )

    def _delete_old_metadata(self, io, base_metadata, new_metadata) -> None:
        pass


@pytest.fixture
def catalog(tmp_path) -> _LocalCatalog:
    pytest.importorskip(
        "pyiceberg", reason="pyiceberg is only installed in the `airflow` service image"
    )
    pytest.importorskip(
        "pyarrow", reason="pyiceberg needs a FileIO backend to commit anything"
    )
    cat = _LocalCatalog(tmp_path / "warehouse")
    for identifier in MARTS:
        cat.create_table(identifier)
    return cat
