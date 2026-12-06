from __future__ import annotations

from typing import Any
import pytest

from scripts.dev.drop_one_table import (
    check_location_safety,
    check_prefix_for_deletion,
    drop_one_table,
    normalize_table_id,
    parse_location_prefix,
)


class FakeTable:
    def __init__(self, identifier: str | tuple[str, ...], location: str):
        self.identifier = tuple(identifier.split(".")) if isinstance(identifier, str) else identifier
        self._location = location

    def location(self) -> str:
        return self._location


class FakeHMSTable:
    def __init__(self, location: str | None = None, metadata_location: str | None = None):
        if location is not None:
            class SD:
                pass
            self.sd = SD()
            self.sd.location = location
        else:
            self.sd = None
        self.parameters = {}
        if metadata_location:
            self.parameters["metadata_location"] = metadata_location


class FakeThriftHMSClient:
    def __init__(
        self,
        tables_by_db: dict[str, list[str]],
        table_objects: dict[tuple[str, str], Any] | None = None,
        should_fail_get_all: bool = False,
        should_fail_get_table: bool = False,
    ):
        self.tables_by_db = tables_by_db
        self.table_objects = table_objects or {}
        self.should_fail_get_all = should_fail_get_all
        self.should_fail_get_table = should_fail_get_table

    def __enter__(self) -> FakeThriftHMSClient:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass

    def get_all_tables(self, db_name: str) -> list[str]:
        if self.should_fail_get_all:
            raise ConnectionError("HMS connection failed in get_all_tables")
        return list(self.tables_by_db.get(db_name, []))

    def get_table(self, dbname: str, tbl_name: str) -> Any:
        if self.should_fail_get_table:
            raise ConnectionError("HMS connection failed in get_table")
        return self.table_objects.get((dbname, tbl_name), FakeHMSTable())


class FakeCatalog:
    def __init__(
        self,
        tables: dict[str, str],
        namespaces: list[str] | None = None,
        client: Any = None,
    ):
        self.tables = tables
        self.dropped_tables: list[Any] = []
        self._custom_namespaces = namespaces
        if client is not None:
            self._client = client

    def list_namespaces(self) -> list[tuple[str]]:
        if self._custom_namespaces is not None:
            return [(ns,) for ns in sorted(self._custom_namespaces)]
        namespaces = {tbl.split(".")[0] for tbl in self.tables if "." in tbl}
        return [(ns,) for ns in sorted(namespaces)]

    def list_tables(self, namespace: str | tuple[str, ...]) -> list[tuple[str, str]]:
        ns_str = namespace[0] if isinstance(namespace, tuple) else namespace
        result = []
        for tbl in self.tables:
            parts = tbl.split(".")
            if len(parts) == 2 and parts[0] == ns_str:
                result.append((parts[0], parts[1]))
        return sorted(result)

    def load_table(self, identifier: str | tuple[str, ...]) -> FakeTable:
        tbl_id = normalize_table_id(identifier)
        if tbl_id not in self.tables:
            raise KeyError(f"Table '{tbl_id}' not found")
        return FakeTable(tbl_id, self.tables[tbl_id])

    def drop_table(self, identifier: str | tuple[str, ...]) -> None:
        tbl_id = normalize_table_id(identifier)
        self.dropped_tables.append(tbl_id)


def test_shared_location_rejected():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated/shared_path",
        "curated.other_tbl": "s3a://lakehouse/warehouse/curated/shared_path",
    })
    with pytest.raises(ValueError, match="Location trùng"):
        drop_one_table("curated.target_tbl", catalog=catalog, execute=False)


def test_parent_location_rejected():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated/parent",
        "curated.other_tbl": "s3a://lakehouse/warehouse/curated/parent/child",
    })
    with pytest.raises(ValueError, match="Location là cha"):
        drop_one_table("curated.target_tbl", catalog=catalog, execute=False)


def test_child_location_rejected():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated/parent/child",
        "curated.other_tbl": "s3a://lakehouse/warehouse/curated/parent",
    })
    with pytest.raises(ValueError, match="Location là con"):
        drop_one_table("curated.target_tbl", catalog=catalog, execute=False)


def test_distinct_location_dry_run_plan():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated/target_tbl",
        "curated.other_tbl": "s3a://lakehouse/warehouse/curated/other_tbl",
    })
    plan = drop_one_table("curated.target_tbl", catalog=catalog, execute=False)
    assert plan["table"] == "curated.target_tbl"
    assert plan["location"] == "s3a://lakehouse/warehouse/curated/target_tbl"
    assert plan["prefix"] == "warehouse/curated/target_tbl"
    assert plan["other_tables_checked"] == 1
    assert catalog.dropped_tables == []


def test_distinct_location_execute_without_delete_files():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated/target_tbl",
        "curated.other_tbl": "s3a://lakehouse/warehouse/curated/other_tbl",
    })
    commands_run = []
    plan = drop_one_table(
        "curated.target_tbl",
        catalog=catalog,
        execute=True,
        delete_files=False,
        rm_runner=commands_run.append,
    )
    assert catalog.dropped_tables == ["curated.target_tbl"]
    assert commands_run == []
    assert plan["execute"] is True


def test_distinct_location_execute_with_delete_files():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated/target_tbl",
        "curated.other_tbl": "s3a://lakehouse/warehouse/curated/other_tbl",
    })
    commands_run = []
    plan = drop_one_table(
        "curated.target_tbl",
        catalog=catalog,
        execute=True,
        delete_files=True,
        bucket="lakehouse",
        rm_runner=commands_run.append,
    )
    assert catalog.dropped_tables == ["curated.target_tbl"]
    assert len(commands_run) == 1
    assert commands_run[0] == [
        "docker", "exec", "minio", "mc", "rm",
        "--recursive", "--force",
        "local/lakehouse/warehouse/curated/target_tbl/",
    ]


def test_empty_prefix_rejected():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/",
        "curated.other_tbl": "s3a://lakehouse/warehouse/other",
    })
    with pytest.raises(ValueError, match="Tiền tố MinIO rỗng"):
        drop_one_table("curated.target_tbl", catalog=catalog, execute=True, delete_files=True)


def test_warehouse_prefix_rejected():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/",
        "curated.other_tbl": "s3a://lakehouse/other_ns/tbl",
    })
    with pytest.raises(ValueError, match="thư mục kho chung"):
        drop_one_table("curated.target_tbl", catalog=catalog, execute=True, delete_files=True)


def test_prefix_parent_of_another_table_rejected():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated",
        "curated.other_tbl": "s3a://lakehouse/warehouse/curated/tbl2",
    })
    with pytest.raises(ValueError, match="Location là cha"):
        drop_one_table("curated.target_tbl", catalog=catalog, execute=True, delete_files=True)


def test_delete_files_dry_run_does_not_execute():
    catalog = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated/target_tbl",
    })
    commands_run = []
    plan = drop_one_table(
        "curated.target_tbl",
        catalog=catalog,
        execute=False,
        delete_files=True,
        rm_runner=commands_run.append,
    )
    assert catalog.dropped_tables == []
    assert commands_run == []
    assert plan["minio_cmd"] == [
        "docker", "exec", "minio", "mc", "rm",
        "--recursive", "--force",
        "local/lakehouse/warehouse/curated/target_tbl/",
    ]


def test_string_prefix_collision_not_parent_child():
    catalog = FakeCatalog({
        "x.curated_fields_price": "s3a://lakehouse/warehouse/x.db/curated_fields_price",
        "x.curated_fields_price_daily": "s3a://lakehouse/warehouse/x.db/curated_fields_price_daily",
    })
    commands_run = []
    plan1 = drop_one_table(
        "x.curated_fields_price",
        catalog=catalog,
        execute=True,
        delete_files=True,
        rm_runner=commands_run.append,
    )
    assert plan1["prefix"] == "warehouse/x.db/curated_fields_price"
    assert catalog.dropped_tables == ["x.curated_fields_price"]
    assert commands_run[-1][-1] == "local/lakehouse/warehouse/x.db/curated_fields_price/"

    plan2 = drop_one_table(
        "x.curated_fields_price_daily",
        catalog=catalog,
        execute=True,
        delete_files=True,
        rm_runner=commands_run.append,
    )
    assert plan2["prefix"] == "warehouse/x.db/curated_fields_price_daily"
    assert catalog.dropped_tables == ["x.curated_fields_price", "x.curated_fields_price_daily"]
    assert commands_run[-1][-1] == "local/lakehouse/warehouse/x.db/curated_fields_price_daily/"


def test_namespace_prefix_rejected():
    catalog1 = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated.db",
    })
    with pytest.raises(ValueError, match="cấp namespace"):
        drop_one_table("curated.target_tbl", catalog=catalog1, execute=True, delete_files=True)

    catalog2 = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/curated.db",
    })
    with pytest.raises(ValueError, match="cấp namespace"):
        drop_one_table("curated.target_tbl", catalog=catalog2, execute=True, delete_files=True)

    catalog3 = FakeCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated",
    })
    with pytest.raises(ValueError, match="quá nông"):
        drop_one_table("curated.target_tbl", catalog=catalog3, execute=True, delete_files=True)


def test_prefix_not_matching_target_location_rejected():
    with pytest.raises(ValueError, match="không đúng bằng location của bảng"):
        check_prefix_for_deletion(
            prefix="warehouse/curated.db/other_tbl",
            other_locations={},
            target_location="s3a://lakehouse/warehouse/curated.db/target_tbl",
        )


def test_hms_client_view_location_conflict_rejected():
    catalog = FakeCatalog(
        tables={"curated.target_tbl": "s3a://lakehouse/warehouse/curated.db/target_tbl"},
        namespaces=["curated"],
    )
    hms_client = FakeThriftHMSClient(
        tables_by_db={"curated": ["target_tbl", "curated_view"]},
        table_objects={
            ("curated", "target_tbl"): FakeHMSTable(location="s3a://lakehouse/warehouse/curated.db/target_tbl"),
            ("curated", "curated_view"): FakeHMSTable(location="s3a://lakehouse/warehouse/curated.db/target_tbl"),
        },
    )
    catalog._client = hms_client

    with pytest.raises(ValueError, match="Location trùng"):
        drop_one_table("curated.target_tbl", catalog=catalog, execute=False)


def test_hms_client_view_location_distinct_accepted():
    catalog = FakeCatalog(
        tables={"curated.target_tbl": "s3a://lakehouse/warehouse/curated.db/target_tbl"},
        namespaces=["curated"],
    )
    hms_client = FakeThriftHMSClient(
        tables_by_db={"curated": ["target_tbl", "curated_view"]},
        table_objects={
            ("curated", "target_tbl"): FakeHMSTable(location="s3a://lakehouse/warehouse/curated.db/target_tbl"),
            ("curated", "curated_view"): FakeHMSTable(location="s3a://lakehouse/warehouse/curated.db/curated_view"),
        },
    )
    catalog._client = hms_client

    plan = drop_one_table("curated.target_tbl", catalog=catalog, execute=False)
    assert plan["other_tables_checked"] == 1


def test_hms_client_failure_fails_closed():
    catalog = FakeCatalog(
        tables={"curated.target_tbl": "s3a://lakehouse/warehouse/curated.db/target_tbl"},
        namespaces=["curated"],
    )
    hms_client_fail = FakeThriftHMSClient(
        tables_by_db={"curated": ["target_tbl"]},
        should_fail_get_all=True,
    )
    catalog._client = hms_client_fail

    with pytest.raises(RuntimeError, match="Không thể liệt kê bảng/view"):
        drop_one_table("curated.target_tbl", catalog=catalog, execute=False)


def test_load_table_failure_without_hms_fails_closed():
    class BrokenCatalog(FakeCatalog):
        def load_table(self, identifier: str | tuple[str, ...]) -> FakeTable:
            tbl_id = normalize_table_id(identifier)
            if tbl_id == "curated.broken_tbl":
                raise IOError("Corrupted table metadata")
            return super().load_table(identifier)

    catalog = BrokenCatalog({
        "curated.target_tbl": "s3a://lakehouse/warehouse/curated.db/target_tbl",
        "curated.broken_tbl": "s3a://lakehouse/warehouse/curated.db/broken_tbl",
    })
    with pytest.raises(RuntimeError, match="Không thể tải bảng/view"):
        drop_one_table("curated.target_tbl", catalog=catalog, execute=False)

