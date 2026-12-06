import csv
import sys
from collections import defaultdict
from pathlib import Path

import pytest
import yaml

from common.vocabulary import (
    VALID_GRAINS,
    VALID_ROLES,
    load_all_raw_fields,
    load_areas,
    load_concepts,
    load_field_concept_map,
    load_raw_fields,
)
from common.vocabulary_guard import (
    check_concept_areas_exist,
    check_every_concept_has_fields,
    check_every_field_mapped_once,
    check_grains_valid,
    check_roles_valid,
    check_vocabulary_reaches_raw,
    check_raw_name_collisions,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
VOCAB_DIR = REPO_ROOT / "contracts" / "vocabulary"
DATA_SOURCES = REPO_ROOT / "configs" / "sources" / "data_sources.yaml"
RAW_FIELDS_DIR = VOCAB_DIR / "raw_fields"
SHARADAR_ENDPOINTS = {"tickers", "stocks", "funds", "daily", "fundamentals", "actions", "events", "sp500", "insiders", "holdings_ticker"}
AREAS = VOCAB_DIR / "areas.yaml"
CONCEPTS_DIR = VOCAB_DIR / "concepts"
FIELD_MAP = VOCAB_DIR / "field_concept_map.yaml"
FIXTURE_MODEL_READS = REPO_ROOT / "tests" / "metadata" / "fixtures" / "model_reads.tsv"
SHARADAR_CONTRACTS_DIR = REPO_ROOT / "contracts" / "raw" / "sharadar"
FRED_CONTRACTS_DIR = REPO_ROOT / "contracts" / "raw" / "fred"
ALPACA_CONTRACTS_DIR = REPO_ROOT / "contracts" / "raw" / "alpaca"


def test_sharadar_inventory_covers_the_ten_tables():
    fields = load_raw_fields(RAW_FIELDS_DIR / "sharadar.yaml")
    assert {f.source for f in fields} == {"sharadar"}
    assert {f.endpoint for f in fields} == SHARADAR_ENDPOINTS
    assert len(fields) == 239
    assert len({(f.endpoint, f.field) for f in fields}) == 239


def test_sharadar_inventory_uses_vendor_column_names():
    tickers = {f.field for f in load_raw_fields(RAW_FIELDS_DIR / "sharadar.yaml") if f.endpoint == "tickers"}
    assert "table" in tickers and "source_table" not in tickers


def test_sharadar_inventory_meaning_non_empty_except_known_gaps():
    fields = load_raw_fields(RAW_FIELDS_DIR / "sharadar.yaml")
    empty_meanings = {(f.endpoint, f.field) for f in fields if not f.meaning.strip()}
    assert empty_meanings == {("fundamentals", "date"), ("insiders", "date")}


def test_fred_inventory_has_the_observation_fields():
    fields = load_raw_fields(RAW_FIELDS_DIR / "fred.yaml")
    assert {f.endpoint for f in fields} == {"series_observations"}
    assert len(fields) == 4


def test_fifteen_areas_eleven_active_four_empty():
    areas = load_areas(AREAS)
    assert len(areas) == 15
    assert len([a for a in areas if a.status == "active"]) == 11
    empty = [a for a in areas if a.status == "empty"]
    assert {a.code for a in empty} == {"bd", "ba", "cn", "cd"}
    assert all(a.empty_reason.strip() for a in empty)


def test_forty_concepts_across_eleven_files():
    concepts = load_concepts(CONCEPTS_DIR)
    assert len(concepts) == 43
    assert len({c.area_code for c in concepts}) == 11


def test_concept_names_are_unique():
    names = [c.name for c in load_concepts(CONCEPTS_DIR)]
    assert len(names) == len(set(names))


def test_every_concept_declares_a_valid_grain():
    for concept in load_concepts(CONCEPTS_DIR):
        assert concept.grain in VALID_GRAINS, concept.name


def test_all_roles_declared_so_far_are_valid():
    assert len(VALID_ROLES) == 7
    assert check_roles_valid(load_field_concept_map(FIELD_MAP)) == []


def _raw_columns():
    with DATA_SOURCES.open("r", encoding="utf-8") as handle:
        sources = yaml.safe_load(handle)["sources"]
    columns = defaultdict(set)
    for src_name, contracts_dir in (
        ("sharadar", SHARADAR_CONTRACTS_DIR),
        ("fred", FRED_CONTRACTS_DIR),
        ("alpaca", ALPACA_CONTRACTS_DIR),
    ):
        valid_endpoints = set(sources.get(src_name, {}).get("endpoints", {}).keys())
        for path in contracts_dir.glob("*.schema.yaml"):
            with path.open("r", encoding="utf-8") as handle:
                contract = yaml.safe_load(handle)
            endpoint = contract.get("source_endpoint")
            if endpoint not in valid_endpoints:
                raise ValueError(
                    f"{path.name}: source_endpoint '{endpoint}' không có trong "
                    f"{DATA_SOURCES.name} cho nguồn '{src_name}'."
                )
            for column in contract.get("columns", []):
                source = str(column.get("source") or "")
                if source and not source.startswith("@"):
                    columns[(src_name, endpoint)].add(source)

    return dict(columns)


def _endpoints_without_contract():
    with DATA_SOURCES.open("r", encoding="utf-8") as handle:
        sources = yaml.safe_load(handle)["sources"]
    disabled = set()
    for src_name in ("sharadar", "fred", "alpaca"):
        endpoints = sources.get(src_name, {}).get("endpoints", {})
        for ep_name, entry in endpoints.items():
            if not entry.get("enabled"):
                disabled.add((src_name, ep_name))
    return frozenset(disabled - set(_raw_columns()))


def test_fence_1_every_field_mapped_exactly_once():
    assert check_every_field_mapped_once(load_all_raw_fields(RAW_FIELDS_DIR), load_field_concept_map(FIELD_MAP)) == []


def test_fence_2_every_concept_has_at_least_one_field():
    assert check_every_concept_has_fields(load_concepts(CONCEPTS_DIR), load_field_concept_map(FIELD_MAP)) == []


def test_no_source_exemption_is_pinned_to_five_concepts():
    concepts = load_concepts(CONCEPTS_DIR)
    assert {c.name for c in concepts if c.no_source} == {
        "Country",
        "Earnings Announcement",
        "Macro Series",
        "Market Index",
        "Trading Day",
    }


def test_fence_3_every_concept_sits_in_an_active_area():
    assert check_concept_areas_exist(load_areas(AREAS), load_concepts(CONCEPTS_DIR)) == []


def test_fence_4_no_raw_name_shared_across_concepts():
    assert check_raw_name_collisions(load_field_concept_map(FIELD_MAP)) == []


def test_fence_5_every_vocabulary_field_reaches_raw():
    violations = check_vocabulary_reaches_raw(
        load_all_raw_fields(RAW_FIELDS_DIR), _raw_columns(), _endpoints_without_contract()
    )
    assert violations == []


def test_unresolvable_source_endpoint_is_not_silent(tmp_path, monkeypatch):
    contract = tmp_path / "raw_sharadar_bogus.schema.yaml"
    contract.write_text(
        "source_endpoint: khong_ton_tai\ncolumns:\n- name: ticker\n  source: ticker\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "SHARADAR_CONTRACTS_DIR", tmp_path)
    with pytest.raises(ValueError, match="khong_ton_tai"):
        _raw_columns()


def test_fence_6_every_concept_has_a_valid_grain():
    assert check_grains_valid(load_concepts(CONCEPTS_DIR)) == []


def test_all_252_mappings_are_loaded():
    assert len(load_field_concept_map(FIELD_MAP)) == 252


def _active_sources() -> list[str]:
    with DATA_SOURCES.open("r", encoding="utf-8") as handle:
        return list(yaml.safe_load(handle)["sources"])


def test_every_active_source_has_an_inventory():
    active = _active_sources()
    assert active, "active_sources không được rỗng"
    for src in active:
        inv_path = RAW_FIELDS_DIR / f"{src}.yaml"
        assert inv_path.is_file(), f"Nguồn active '{src}' thiếu kho field {inv_path}"


def test_every_active_source_is_fully_mapped():
    active = _active_sources()
    all_mappings = load_field_concept_map(FIELD_MAP)
    for src in active:
        fields = load_raw_fields(RAW_FIELDS_DIR / f"{src}.yaml")
        src_mappings = [m for m in all_mappings if m.source == src]
        violations = check_every_field_mapped_once(fields, src_mappings)
        assert violations == [], f"Nguồn '{src}' chưa được ánh xạ đầy đủ: {violations}"


def test_sharadar_renamed_column_still_reaches_raw():
    mappings = [m for m in load_field_concept_map(FIELD_MAP) if m.source == "sharadar" and m.endpoint == "tickers"]
    table_m = next(m for m in mappings if m.field == "table")
    assert table_m.raw_name == "source_table"
    raw_cols = _raw_columns()
    assert "table" in raw_cols[("sharadar", "tickers")]


def _to_snake(name: str) -> str:
    return "_".join(w.lower() for w in name.split())


def test_every_standardize_model_of_an_active_source_has_a_concept():
    concepts = load_concepts(CONCEPTS_DIR)
    concept_map = {(c.area_code, _to_snake(c.name)): c for c in concepts}
    helper_models = {
        "std_cm_rewrite_floor_probe",
        "std_cm_l2_probe",
        "std_cm_bvc_probe",
        "std_cm_bvc_probe_system_time",
        "std_cm_bvc_probe_roll",
        "std_cm_session_calendar",
        "std_cm_publisher_calendar",
    }

    fixture_models = set()
    if FIXTURE_MODEL_READS.exists():
        with FIXTURE_MODEL_READS.open("r", encoding="utf-8") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            fixture_models = {row["model"] for row in reader}

    sql_models = {
        p.stem
        for p in (REPO_ROOT / "analytics/dbt/models/standardize").glob("**/std_*.sql")
    }

    all_models = sorted((fixture_models | sql_models) - helper_models)
    missing = []
    for model in all_models:
        parts = model.split("_", 2)
        if len(parts) < 3 or parts[0] != "std":
            missing.append((model, "tên model không đúng quy ước std_<area>_<snake>"))
            continue
        area, snake = parts[1], parts[2]
        base_snake = snake.removesuffix("_version")
        if (area, snake) not in concept_map and (area, base_snake) not in concept_map:
            missing.append((model, f"không tìm thấy concept cho ({area}, {snake})"))

    assert not missing, f"Các model standardize chưa có concept: {missing}"


def test_model_reads_only_fields_of_its_own_concept():
    concepts = load_concepts(CONCEPTS_DIR)
    by_snake = {_to_snake(c.name): c for c in concepts}
    by_name = {c.name: c for c in concepts}

    mappings = load_field_concept_map(FIELD_MAP)
    mapping_dict = {(m.source, m.endpoint, m.field): m for m in mappings}

    concept_endpoints: dict[str, set[tuple[str, str]]] = {}
    for m in mappings:
        concept_endpoints.setdefault(m.concept, set()).add((m.source, m.endpoint))

    events = [
        "cash_dividend",
        "delisting_event",
        "ipo_event",
        "merger_acquisition",
        "spinoff",
        "stock_split",
        "symbol_change_event",
    ]
    exceptions = {}
    for ev in events:
        exceptions[(f"std_ev_{ev}", "actions.name")] = (
            f"tên công ty từ bảng actions mang theo sự kiện {ev} để tiện tra cứu"
        )
        exceptions[(f"std_ev_{ev}", "actions.contraname")] = (
            f"tên công ty đối ứng từ bảng actions mang theo sự kiện {ev} để tiện tra cứu"
        )

    for f in ["ev", "evebit", "evebitda", "marketcap", "pb", "pe", "ps", "sharefactor"]:
        exceptions[("std_ac_vendor_financial_metric", f"fundamentals.{f}")] = (
            f"chỉ số định giá/vốn hoá/hệ số {f} do nhà cung cấp tính tại ngày nộp báo cáo, lưu cùng bảng vendor financial metric"
        )

    exceptions[("std_pd_security", "tickers.name")] = (
        "tên công ty từ bảng tickers mang sang chiều chứng khoán để tiện tra cứu"
    )
    exceptions[("std_pd_security", "tickers.secfilings")] = (
        "đường dẫn hồ sơ SEC từ bảng tickers mang sang chiều chứng khoán để phục vụ tra cứu"
    )
    exceptions[("std_ac_valuation_metric", "daily.marketcap")] = (
        "vốn hoá thị trường vendor tính hàng ngày gộp vào valuation metric theo S4, S10"
    )

    assert len(exceptions) == 25, f"Kỳ vọng đúng 25 ngoại lệ, đo được {len(exceptions)}"

    measured_violations = set()
    with FIXTURE_MODEL_READS.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            model = row["model"]
            src = row["source"]
            ep = row["endpoint"]
            fld = row["field"]
            parts = model.split("_", 2)
            if len(parts) < 3 or parts[0] != "std":
                continue
            snake = parts[2]
            concept = by_snake.get(snake)
            if not concept:
                continue
            parent = by_name.get(concept.subtype_of) if concept.subtype_of else concept
            target_endpoints = concept_endpoints.get(concept.name, set()) | concept_endpoints.get(
                parent.name, set()
            )
            if (src, ep) in target_endpoints:
                m = mapping_dict.get((src, ep, fld))
                if m and m.role == "attribute":
                    if m.concept != concept.name and m.concept != parent.name:
                        measured_violations.add((model, f"{ep}.{fld}"))

    assert measured_violations == set(exceptions.keys()), (
        f"Lệch tập ngoại lệ: thừa={measured_violations - set(exceptions.keys())}, "
        f"thiếu={set(exceptions.keys()) - measured_violations}"
    )


def test_unmodeled_fields_carry_a_reason():
    mappings = load_field_concept_map(FIELD_MAP)
    sharadar_fred_mappings = [m for m in mappings if m.source in ("sharadar", "fred")]

    fixture_fields = set()
    with FIXTURE_MODEL_READS.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            fixture_fields.add((row["source"], row["endpoint"], row["field"]))

    all_fields = {(m.source, m.endpoint, m.field) for m in sharadar_fred_mappings}
    unmodeled_in_fixture = all_fields - fixture_fields
    flagged_not_modeled = {
        (m.source, m.endpoint, m.field)
        for m in sharadar_fred_mappings
        if m.not_modeled.strip()
    }

    assert len(flagged_not_modeled) == 18, f"Kỳ vọng 18 field not_modeled (S11 thêm 3 ticker), đo được {len(flagged_not_modeled)}"
    assert unmodeled_in_fixture == flagged_not_modeled


def test_lineage_fields_are_never_modeled():
    mappings = load_field_concept_map(FIELD_MAP)
    lineage_mappings = [m for m in mappings if m.role == "lineage"]
    assert len(lineage_mappings) == 6, f"Kỳ vọng 6 dòng lineage, đo được {len(lineage_mappings)}"
    assert all(m.not_modeled.strip() for m in lineage_mappings)
