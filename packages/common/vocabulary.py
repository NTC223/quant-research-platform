from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class RawField:
    source: str
    api: str
    endpoint: str
    field: str
    type: str
    meaning: str


def _load_yaml(path: str | Path) -> dict:
    with Path(path).open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def load_raw_fields(path: str | Path) -> list[RawField]:
    payload = _load_yaml(path)
    source = payload["source"]
    return [RawField(source=source, **entry) for entry in payload["fields"]]


def load_all_raw_fields(directory: str | Path) -> list[RawField]:
    fields: list[RawField] = []
    for path in sorted(Path(directory).glob("*.yaml")):
        fields.extend(load_raw_fields(path))
    return fields


def load_excluded_endpoints(path: str | Path) -> dict[str, str]:
    payload = _load_yaml(path)
    return {
        entry["endpoint"]: entry["reason"]
        for entry in (payload.get("excluded_endpoints") or [])
    }


VALID_GRAINS = frozenset({"dimension", "daily_fact", "period_fact", "event", "series"})

VALID_ROLES = frozenset(
    {
        "identity",
        "event_date",
        "known_from_date",
        "attribute",
        "reference",
        "unknown",
        "lineage",
    }
)


@dataclass(frozen=True)
class Area:
    code: str
    name: str
    status: str
    empty_reason: str = ""


@dataclass(frozen=True)
class Concept:
    name: str
    area_code: str
    grain: str
    description: str
    source_endpoints: dict[str, tuple[str, ...]]
    no_source: bool = False
    subtype_of: str = ""


@dataclass(frozen=True)
class Mapping:
    source: str
    endpoint: str
    field: str
    concept: str
    role: str
    raw_name: str
    not_modeled: str = ""


def load_areas(path: str | Path) -> list[Area]:
    payload = _load_yaml(path)
    return [Area(**entry) for entry in payload["areas"]]


def load_concepts(directory: str | Path) -> list[Concept]:
    concepts: list[Concept] = []
    for file_path in sorted(Path(directory).glob("*.yaml")):
        payload = _load_yaml(file_path)
        area_code = payload["area_code"]
        for entry in payload["concepts"]:
            raw_endpoints = entry["source_endpoints"]
            if isinstance(raw_endpoints, list):
                raise ValueError(
                    f"{file_path.name}: concept {entry['name']} khai source_endpoints dạng list; phải là dict theo nguồn"
                )
            source_endpoints = {
                src: tuple(eps) for src, eps in raw_endpoints.items()
            }
            concepts.append(
                Concept(
                    name=entry["name"],
                    area_code=area_code,
                    grain=entry["grain"],
                    description=entry["description"],
                    source_endpoints=source_endpoints,
                    no_source=entry.get("no_source", False),
                    subtype_of=entry.get("subtype_of", ""),
                )
            )
    return concepts


def load_field_concept_map(path: str | Path) -> list[Mapping]:
    payload = _load_yaml(path)
    return [Mapping(**entry) for entry in payload["mappings"]]
