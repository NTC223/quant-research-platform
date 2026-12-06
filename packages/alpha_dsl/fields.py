from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from .types import ValueType


class Grain(str, Enum):
    SYMBOL_DAILY = "symbol_daily"
    MACRO_DAILY = "macro_daily"
    GROUP_DAILY = "group_daily"


@dataclass(frozen=True)
class FieldSpec:
    name: str
    value_type: ValueType
    description: str | None = None
    grain: Grain = Grain.SYMBOL_DAILY
    mart_column: str | None = None
    expression: str | None = None
    unit: str | None = None
    lookback: int | None = None
    sign: str | None = None
    pit_semantics: str | None = None
    dsl_unit: str | None = None
    basis_price: int = 0
    basis_split: int = 0
    mart: str | None = None


class FieldCatalog(Protocol):
    def resolve(self, name: str) -> FieldSpec | None: ...


class InMemoryFieldCatalog:
    def __init__(self, fields: dict[str, FieldSpec | ValueType] | None = None):
        self._fields: dict[str, FieldSpec] = {}
        for name, spec in (fields or default_field_specs()).items():
            self._fields[name] = spec if isinstance(spec, FieldSpec) else FieldSpec(name, spec)

    def resolve(self, name: str) -> FieldSpec | None:
        return self._fields.get(name)

    def names(self) -> set[str]:
        return set(self._fields)


def default_field_specs() -> dict[str, FieldSpec]:
    numeric = ValueType.NUMERIC_MATRIX
    group = ValueType.GROUP_FIELD
    names = {
        "open": numeric,
        "high": numeric,
        "low": numeric,
        "close": numeric,
        "volume": numeric,
        "vwap": numeric,
        "returns": numeric,
        "adv20": numeric,
        "fnd2_ebitdm": numeric,
        "fnd2_ebitfr": numeric,
        "fn_assets_fair_val_a": numeric,
        "fn_liab_fair_val_l1_a": numeric,
        "industry": group,
        "sector": group,
    }
    return {name: FieldSpec(name, value_type) for name, value_type in names.items()}
