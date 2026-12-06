from common.vocabulary import Area, Concept, Mapping, RawField
from common.vocabulary_guard import (
    check_concept_areas_exist,
    check_every_concept_has_fields,
    check_every_field_mapped_once,
    check_grains_valid,
    check_roles_valid,
    check_vocabulary_reaches_raw,
    check_raw_name_collisions,
)


def _field(source="sharadar", endpoint="actions", field="action"):
    return RawField(source=source, api="Actions", endpoint=endpoint, field=field, type="string", meaning="x")


def _concept(name="Corporate Action", area_code="ev", grain="event", no_source=False, subtype_of=""):
    return Concept(
        name=name,
        area_code=area_code,
        grain=grain,
        description="d",
        source_endpoints={"sharadar": ("actions",)},
        no_source=no_source,
        subtype_of=subtype_of,
    )


def _mapping(source="sharadar", endpoint="actions", field="action", concept="Corporate Action", role="attribute", raw_name="action"):
    return Mapping(source=source, endpoint=endpoint, field=field, concept=concept, role=role, raw_name=raw_name)


def test_unmapped_field_is_violation():
    v = check_every_field_mapped_once([_field()], [])
    assert any("action" in m for m in v)


def test_field_mapped_twice_is_violation():
    v = check_every_field_mapped_once([_field()], [_mapping(), _mapping(concept="Stock Split")])
    assert any("action" in m for m in v)


def test_mapping_for_unknown_field_is_violation():
    v = check_every_field_mapped_once([_field()], [_mapping(), _mapping(field="ghost")])
    assert any("ghost" in m for m in v)


def test_clean_field_mapping_passes():
    assert check_every_field_mapped_once([_field()], [_mapping()]) == []


def test_at_prefixed_field_is_exempt_from_unknown_field_check():
    v = check_every_field_mapped_once([_field()], [_mapping(), _mapping(field="@run_date")])
    assert v == []


def test_concept_with_no_fields_is_violation():
    v = check_every_concept_has_fields([_concept(), _concept(name="Price Target")], [_mapping()])
    assert any("Price Target" in m for m in v)


def test_no_source_concept_with_no_fields_is_exempt():
    v = check_every_concept_has_fields(
        [_concept(), _concept(name="Trading Day", no_source=True)], [_mapping()]
    )
    assert not any("Trading Day" in m for m in v)


def test_subtype_of_concept_with_valid_parent_is_exempt():
    parent = _concept(name="Corporate Action")
    child = _concept(name="Spinoff", subtype_of="Corporate Action")
    mapping = _mapping(concept="Corporate Action")
    assert check_every_concept_has_fields([parent, child], [mapping]) == []


def test_subtype_of_nonexistent_parent_is_violation():
    child = _concept(name="Spinoff", subtype_of="Corporate Action")
    v = check_every_concept_has_fields([child], [])
    assert any("không tồn tại" in m and "Corporate Action" in m for m in v)


def test_subtype_of_parent_also_subtype_is_violation():
    grandparent = _concept(name="Base Event")
    parent = _concept(name="Corporate Action", subtype_of="Base Event")
    child = _concept(name="Spinoff", subtype_of="Corporate Action")
    mapping = _mapping(concept="Base Event")
    v = check_every_concept_has_fields([grandparent, parent, child], [mapping])
    assert any("cũng là kiểu con" in m and "Corporate Action" in m for m in v)


def test_subtype_of_parent_with_no_fields_is_violation():
    parent = _concept(name="Corporate Action")
    child = _concept(name="Spinoff", subtype_of="Corporate Action")
    v = check_every_concept_has_fields([parent, child], [])
    assert any("không có field" in m and "Corporate Action" in m for m in v)


def test_concept_in_unknown_area_is_violation():
    v = check_concept_areas_exist([Area(code="ev", name="Event", status="active")], [_concept(area_code="zz")])
    assert any("zz" in m for m in v)


def test_concept_in_empty_area_is_violation():
    areas = [Area(code="ba", name="Business Activity", status="empty", empty_reason="r")]
    v = check_concept_areas_exist(areas, [_concept(area_code="ba")])
    assert any("ba" in m for m in v)


def test_same_raw_name_across_two_concepts_is_violation():
    mappings = [
        _mapping(endpoint="/income-statement", field="netIncome", concept="Income Statement", raw_name="net_income"),
        _mapping(endpoint="/cash-flow-statement", field="netIncome", concept="Cash Flow Statement", raw_name="net_income"),
    ]
    v = check_raw_name_collisions(mappings)
    assert any("net_income" in m for m in v)


def test_same_raw_name_inside_one_concept_is_allowed():
    mappings = [
        _mapping(endpoint="/dividends", field="dividend", raw_name="dividend"),
        _mapping(endpoint="/dividends-calendar", field="dividend", raw_name="dividend"),
    ]
    assert check_raw_name_collisions(mappings) == []


def test_shared_date_vocabulary_across_concepts_is_allowed():
    mappings = [
        _mapping(endpoint="/income-statement", field="date", concept="Income Statement",
                 role="event_date", raw_name="period_end_date"),
        _mapping(endpoint="/cash-flow-statement", field="date", concept="Cash Flow Statement",
                 role="event_date", raw_name="period_end_date"),
    ]
    assert check_raw_name_collisions(mappings) == []


def test_shared_identity_vocabulary_across_concepts_is_allowed():
    mappings = [
        _mapping(endpoint="/profile", field="symbol", concept="Listing",
                 role="identity", raw_name="symbol"),
        _mapping(endpoint="/dividends", field="symbol", concept="Listing",
                 role="identity", raw_name="symbol"),
    ]
    assert check_raw_name_collisions(mappings) == []


def test_two_fields_of_one_endpoint_sharing_a_name_is_violation():
    mappings = [
        _mapping(endpoint="/profile", field="isin", raw_name="identifier"),
        _mapping(endpoint="/profile", field="cusip", raw_name="identifier"),
    ]
    v = check_raw_name_collisions(mappings)
    assert any("identifier" in m for m in v)


def test_vocabulary_field_without_a_raw_column_is_violation():
    v = check_vocabulary_reaches_raw([_field()], {("sharadar", "actions"): {"other_col"}}, frozenset())
    assert any("action" in m for m in v)


def test_vocabulary_field_present_in_raw_passes():
    assert check_vocabulary_reaches_raw([_field()], {("sharadar", "actions"): {"action"}}, frozenset()) == []


def test_endpoint_with_no_contract_at_all_is_violation():
    v = check_vocabulary_reaches_raw([_field()], {}, frozenset())
    assert any("chưa có contract" in m for m in v)


def test_exempt_endpoint_is_skipped():
    v = check_vocabulary_reaches_raw([_field()], {}, frozenset({("sharadar", "actions")}))
    assert v == []


def test_invalid_grain_is_violation():
    v = check_grains_valid([_concept(grain="snapshot")])
    assert any("snapshot" in m for m in v)


def test_valid_grain_passes():
    assert check_grains_valid([_concept()]) == []


def test_invalid_role_is_violation():
    v = check_roles_valid([_mapping(role="measure")])
    assert any("measure" in m for m in v)


def test_valid_role_passes():
    assert check_roles_valid([_mapping()]) == []


def test_every_concept_with_fields_passes():
    assert check_every_concept_has_fields([_concept()], [_mapping()]) == []


def test_every_concept_with_area_active_passes():
    areas = [Area(code="ev", name="Event", status="active")]
    assert check_concept_areas_exist(areas, [_concept()]) == []


def test_mapping_of_another_source_does_not_cover_a_field():
    fields = [RawField(source="sharadar", api="x", endpoint="daily", field="ev", type="double", meaning="")]
    mappings = [Mapping(source="fred", endpoint="daily", field="ev", concept="C", role="attribute", raw_name="ev")]
    violations = check_every_field_mapped_once(fields, mappings)
    assert any("chưa được ánh xạ" in v and "sharadar" in v for v in violations)
    assert any("không có trong kho" in v and "fred" in v for v in violations)


def test_attribute_name_shared_by_two_sources_is_not_a_collision():
    mappings = [
        Mapping(source="fred", endpoint="series_observations", field="value", concept="Macro Observation", role="attribute", raw_name="value"),
        Mapping(source="sharadar", endpoint="fundamentals", field="revenue", concept="Statement Line Item", role="attribute", raw_name="value"),
    ]
    assert check_raw_name_collisions(mappings) == []


def test_two_fields_of_one_endpoint_sharing_a_name_is_still_a_violation_per_source():
    mappings = [
        Mapping(source="sharadar", endpoint="daily", field="a", concept="C", role="attribute", raw_name="x"),
        Mapping(source="sharadar", endpoint="daily", field="b", concept="C", role="attribute", raw_name="x"),
    ]
    assert len(check_raw_name_collisions(mappings)) == 1


def test_same_endpoint_name_in_two_sources_sharing_a_raw_name_is_not_a_collision():
    mappings = [
        Mapping(source="fred", endpoint="daily", field="a", concept="C", role="attribute", raw_name="x"),
        Mapping(source="sharadar", endpoint="daily", field="b", concept="C", role="attribute", raw_name="x"),
    ]
    assert check_raw_name_collisions(mappings) == []
