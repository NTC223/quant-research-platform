from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping as MappingABC

from common.vocabulary import Area, Concept, Mapping, RawField, VALID_GRAINS, VALID_ROLES


def check_every_field_mapped_once(
    fields: Iterable[RawField], mappings: Iterable[Mapping]
) -> list[str]:
    inventory = {(f.source, f.endpoint, f.field) for f in fields}
    counts = Counter((m.source, m.endpoint, m.field) for m in mappings)

    violations = [
        f"[{source}] field chưa được ánh xạ: {endpoint} :: {field}"
        for source, endpoint, field in sorted(inventory - set(counts))
    ]
    violations += [
        f"[{key[0]}] field được ánh xạ {counts[key]} lần: {key[1]} :: {key[2]}"
        for key in sorted(counts)
        if counts[key] > 1
    ]
    violations += [
        f"[{source}] ánh xạ trỏ vào field không có trong kho: {endpoint} :: {field}"
        for source, endpoint, field in sorted(set(counts) - inventory)
        if not field.startswith("@")
    ]
    return violations


def check_every_concept_has_fields(
    concepts: Iterable[Concept], mappings: Iterable[Mapping]
) -> list[str]:
    concept_list = list(concepts)
    by_name = {c.name: c for c in concept_list}
    claimed = {m.concept for m in mappings}
    violations = []

    for c in sorted(concept_list, key=lambda c: c.name):
        if c.subtype_of:
            parent = by_name.get(c.subtype_of)
            if parent is None:
                violations.append(
                    f"concept {c.name} trỏ subtype_of vào concept không tồn tại: {c.subtype_of}"
                )
            elif parent.subtype_of:
                violations.append(
                    f"concept {c.name} trỏ subtype_of vào concept cha cũng là kiểu con: {c.subtype_of}"
                )
            elif parent.name not in claimed:
                violations.append(
                    f"concept {c.name} trỏ subtype_of vào concept cha không có field: {c.subtype_of}"
                )
            continue

        if c.name not in claimed and not c.no_source:
            violations.append(f"concept không có field nào: {c.name} ({c.area_code})")

    return violations


def check_concept_areas_exist(
    areas: Iterable[Area], concepts: Iterable[Concept]
) -> list[str]:
    by_code = {a.code: a for a in areas}
    violations = []
    for concept in sorted(concepts, key=lambda c: c.name):
        area = by_code.get(concept.area_code)
        if area is None:
            violations.append(f"concept {concept.name} trỏ vào area không tồn tại: {concept.area_code}")
        elif area.status != "active":
            violations.append(f"concept {concept.name} nằm trong area rỗng: {concept.area_code}")
    return violations


def check_raw_name_collisions(mappings: Iterable[Mapping]) -> list[str]:
    violations: list[str] = []

    per_endpoint: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for mapping in mappings:
        per_endpoint[(mapping.source, mapping.endpoint)][mapping.raw_name].add(mapping.field)
    for (source, endpoint) in sorted(per_endpoint):
        for name, source_fields in sorted(per_endpoint[(source, endpoint)].items()):
            if len(source_fields) > 1:
                violations.append(
                    f"[{source}] {endpoint}: raw_name '{name}' bị {len(source_fields)} field "
                    f"dùng chung: {sorted(source_fields)}"
                )

    owners: dict[tuple[str, str], set[str]] = defaultdict(set)
    for mapping in mappings:
        if mapping.role == "attribute":
            owners[(mapping.source, mapping.raw_name)].add(mapping.concept)
    for (source, name), concepts in sorted(owners.items()):
        if len(concepts) > 1:
            violations.append(
                f"[{source}] raw_name '{name}' (role attribute) bị {len(concepts)} concept "
                f"dùng chung: {sorted(concepts)}"
            )

    return violations


def check_vocabulary_reaches_raw(
    fields: Iterable[RawField],
    raw_columns: MappingABC[tuple[str, str], set[str]],
    exempt_endpoints: frozenset[tuple[str, str]],
) -> list[str]:
    by_endpoint: dict[tuple[str, str], set[str]] = defaultdict(set)
    for field in fields:
        by_endpoint[(field.source, field.endpoint)].add(field.field)

    violations = []
    for (source, endpoint) in sorted(by_endpoint):
        key = (source, endpoint)
        if key in exempt_endpoints:
            continue
        if key not in raw_columns:
            violations.append(f"[{source}] {endpoint}: endpoint đang bật nhưng chưa có contract raw nào")
            continue
        for field in sorted(by_endpoint[key] - raw_columns[key]):
            violations.append(f"[{source}] {endpoint}: field '{field}' không tới được raw")
    return violations


def check_grains_valid(concepts: Iterable[Concept]) -> list[str]:
    return [
        f"concept {c.name} khai grain không hợp lệ: {c.grain}"
        for c in sorted(concepts, key=lambda c: c.name)
        if c.grain not in VALID_GRAINS
    ]


def check_roles_valid(mappings: Iterable[Mapping]) -> list[str]:
    return [
        f"[{m.source}] {m.endpoint} :: {m.field} khai role không hợp lệ: {m.role}"
        for m in mappings
        if m.role not in VALID_ROLES
    ]
