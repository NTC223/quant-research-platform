from __future__ import annotations

import datetime as dt

DATA_BUILD_ID_PROPERTY = "data_build_id"

RAW_APPLIED_THROUGH_PROPERTY = "raw_log_applied_through"
RAW_RUN_DATE_PROPERTY = "raw_run_date"


def new_build_id(now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now(dt.timezone.utc)
    return now.strftime("%Y-%m-%dT%H-%M-%SZ")


def stamp(tables: list[str], build_id: str, catalog=None, extra: dict[str, str] | None = None) -> None:
    if extra and DATA_BUILD_ID_PROPERTY in extra:
        raise ValueError(f"extra không được ghi đè {DATA_BUILD_ID_PROPERTY}")
    snapshot_properties = {DATA_BUILD_ID_PROPERTY: build_id, **(extra or {})}

    from pyiceberg.catalog import load_catalog

    cat = catalog or load_catalog("default")
    for name in tables:
        tbl = cat.load_table(name)
        with tbl.transaction() as tx:
            tx.update_snapshot(
                snapshot_properties=snapshot_properties
            ).fast_append().commit()


def stamp_readiness(tables: list[str], build_id: str, catalog=None, extra: dict[str, str] | None = None) -> None:
    stamp(tables, build_id, catalog=catalog, extra=extra)


def main(argv: list[str] | None = None, catalog=None) -> str:
    import argparse
    from pathlib import Path
    import yaml
    from pyiceberg.catalog import load_catalog

    parser = argparse.ArgumentParser(description="Đóng dấu data_build_id lên các bảng curated engine.")
    parser.add_argument("--curated-namespace", default="curated", help="Curated namespace (mặc định 'curated')")
    parser.add_argument("--build-id", default=None, help="Mã build_id chỉ định (mặc định tự sinh theo UTC)")
    parser.add_argument("--applied-through", default=None, help="raw_log_applied_through")
    parser.add_argument("--run-date", default=None, help="raw_run_date")
    parser.add_argument("--tables", nargs="*", default=None, help="Danh sách bảng cần đóng dấu")
    args = parser.parse_args(argv)

    root = Path(__file__).resolve().parents[2]
    incremental_config = root / "configs" / "curated" / "incremental.yaml"
    config = yaml.safe_load(incremental_config.read_text(encoding="utf-8"))
    if args.tables:
        tables = args.tables
    else:
        tables = [f"{args.curated_namespace}.{t}" for t in config["engine_tables"]]

    cat = catalog or load_catalog("default")
    build_id = args.build_id or new_build_id()
    extra = {}
    if args.applied_through:
        extra[RAW_APPLIED_THROUGH_PROPERTY] = args.applied_through
    if args.run_date:
        extra[RAW_RUN_DATE_PROPERTY] = args.run_date

    stamp_readiness(tables, build_id, catalog=cat, extra=extra if extra else None)
    print(build_id)
    return build_id


if __name__ == "__main__":
    main()

