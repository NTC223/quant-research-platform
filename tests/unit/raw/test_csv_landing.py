from pipelines.raw.csv_landing import (
    CsvFile,
    check_header,
    csv_source_columns,
    expected_rows,
    meta_paths_for,
    parse_landing_path,
    select_csv_files,
    success_times,
)

BASE = "s3a://lakehouse/landing/sharadar/stocks"


def p(run_date: str, *args: str) -> str:
    if len(args) == 2:
        mode, name = args
        return f"{BASE}/dt={run_date}/{mode}/{name}"
    elif len(args) == 3:
        slot_id, mode, name = args
        if slot_id == "manual":
            return f"{BASE}/dt={run_date}/{mode}/{name}"
        return f"{BASE}/dt={run_date}/slot={slot_id}/{mode}/{name}"
    raise ValueError(f"Invalid args to p: {args}")


def test_parse_landing_path_splits_run_date_mode_and_name() -> None:
    parsed = parse_landing_path(p("2026-10-05", "incremental", "page-00003.csv"))

    assert (parsed.run_date, parsed.mode, parsed.name) == ("2026-10-05", "incremental", "page-00003.csv")
    assert parsed.slot_id == "manual"


def test_parse_landing_path_rejects_json_envelope_layouts() -> None:
    assert parse_landing_path("s3a://lakehouse/landing/fred/series_observations/dt=2026-10-05/DFF.json") is None
    assert parse_landing_path("s3a://lakehouse/landing/fred/x/dt=2026-10-05__non_2xx/DFF.json") is None


def test_only_modes_with_a_success_marker_count() -> None:
    mtimes = {
        p("2026-10-04", "backfill", "stocks.csv"): 100,
        p("2026-10-04", "backfill", "stocks.meta.json"): 101,
        p("2026-10-04", "backfill", "_SUCCESS.json"): 102,
        p("2026-10-05", "incremental", "page-00000.csv"): 200,
        p("2026-10-05", "incremental", "page-00000.meta.json"): 201,
    }

    assert success_times(mtimes) == {("2026-10-04", "manual", "backfill"): 102}


def test_select_csv_files_pairs_each_csv_with_its_meta() -> None:
    pair = ("2026-10-05", "manual", "incremental")
    paths = [
        p(*pair, "_SUCCESS.json"),
        p(*pair, "page-00000.csv"), p(*pair, "page-00000.meta.json"),
        p(*pair, "page-00001.csv"), p(*pair, "page-00001.meta.json"),
        p("2026-10-04", "manual", "incremental", "page-00000.csv"),
    ]
    metas = {
        p(*pair, "page-00000.meta.json"): {"requested_at": "2026-10-05T01:00:00+00:00", "row_count": 3, "header": ["ticker"]},
        p(*pair, "page-00001.meta.json"): {"requested_at": "2026-10-05T01:00:05+00:00", "row_count": 0, "header": ["ticker"]},
    }

    files, warnings = select_csv_files(paths, metas, pair)

    assert files == [
        CsvFile(path=p(*pair, "page-00000.csv"), requested_at="2026-10-05T01:00:00+00:00", row_count=3, header=["ticker"]),
        CsvFile(path=p(*pair, "page-00001.csv"), requested_at="2026-10-05T01:00:05+00:00", row_count=0, header=["ticker"]),
    ]
    assert warnings == []
    assert expected_rows(files) == 3


def test_a_csv_without_meta_is_skipped_with_a_warning() -> None:
    pair = ("2026-10-05", "manual", "incremental")
    paths = [p(*pair, "_SUCCESS.json"), p(*pair, "page-00000.csv")]

    files, warnings = select_csv_files(paths, {}, pair)

    assert files == []
    assert warnings == [f"csv without meta skipped: {p(*pair, 'page-00000.csv')}"]


def test_meta_paths_for_lists_only_metas_of_the_pair() -> None:
    pair = ("2026-10-05", "manual", "incremental")
    paths = [
        p(*pair, "page-00000.csv"), p(*pair, "page-00000.meta.json"), p(*pair, "_SUCCESS.json"),
        p("2026-10-05", "manual", "backfill", "stocks.meta.json"),
    ]

    assert meta_paths_for(paths, pair) == [p(*pair, "page-00000.meta.json")]


def test_csv_source_columns_ignores_metadata_sources_and_constants() -> None:
    contract = {
        "columns": [
            {"name": "source_table", "source": "table", "type": "string"},
            {"name": "ticker", "source": "ticker", "type": "string"},
            {"name": "series_id", "source": "@partition_key", "type": "string"},
            {"name": "kind", "value": "x", "type": "string"},
        ]
    }

    assert csv_source_columns(contract) == ["table", "ticker"]


def test_check_header_reports_missing_and_extra_columns() -> None:
    missing, extra = check_header(["ticker", "date", "newcol"], ["ticker", "date", "close"])

    assert missing == ["close"]
    assert extra == ["newcol"]
