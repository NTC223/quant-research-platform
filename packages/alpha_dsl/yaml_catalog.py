from __future__ import annotations
from hashlib import sha256
from pathlib import Path
import yaml
from .fields import FieldSpec, Grain
from .types import ValueType
from .units import Unit


class CatalogError(ValueError):
    pass


_VALUE_TYPES = {"numeric_matrix": ValueType.NUMERIC_MATRIX, "group_field": ValueType.GROUP_FIELD}
_GRAINS = {g.value: g for g in Grain}


class YamlFieldCatalog:
    def __init__(self, paths: list[Path]):
        specs: dict[str, FieldSpec] = {}
        for path in paths:
            doc = yaml.safe_load(Path(path).read_text()) or {}
            for raw in doc.get("fields", []):
                spec = _to_spec(raw, path)
                if spec.name in specs:
                    raise CatalogError(f"duplicate field '{spec.name}' ({path})")
                specs[spec.name] = spec
        self._specs = specs

    def resolve(self, name: str) -> FieldSpec | None:
        return self._specs.get(name)

    def names(self) -> set[str]:
        return set(self._specs)

    def specs(self) -> dict[str, FieldSpec]:
        return dict(self._specs)


def _to_spec(raw: dict, path: Path) -> FieldSpec:
    name = raw.get("name")
    if not name:
        raise CatalogError(f"field missing 'name' in {path}")
    vt = _VALUE_TYPES.get(raw.get("value_type"))
    if vt is None:
        raise CatalogError(f"field '{name}': bad value_type {raw.get('value_type')!r}")
    grain = _GRAINS.get(raw.get("grain", "symbol_daily"))
    if grain is None:
        raise CatalogError(f"field '{name}': bad grain {raw.get('grain')!r}")
    mart_column, expression = raw.get("mart_column"), raw.get("expression")
    if bool(mart_column) == bool(expression):
        raise CatalogError(f"field '{name}': set exactly one of mart_column/expression")
    dsl_unit = raw.get("dsl_unit")
    if dsl_unit is not None:
        if vt == ValueType.GROUP_FIELD:
            raise CatalogError(f"field '{name}': group_field must not declare dsl_unit")
        try:
            Unit.parse(str(dsl_unit))
        except ValueError as exc:
            raise CatalogError(f"field '{name}': bad dsl_unit {dsl_unit!r}: {exc}") from None
    mart = raw.get("mart")
    if not mart or not isinstance(mart, str):
        raise CatalogError(f"field '{name}': missing or bad 'mart' in {path}")
    basis = raw.get("basis") or {}
    if not isinstance(basis, dict) or set(basis) - {"price", "split"}:
        raise CatalogError(f"field '{name}': basis only accepts keys price/split, got {basis!r}")
    for key, value in basis.items():
        if isinstance(value, bool) or not isinstance(value, int):
            raise CatalogError(f"field '{name}': basis.{key} must be an integer, got {value!r}")
    return FieldSpec(name=name, value_type=vt, description=raw.get("description"),
                     grain=grain, mart_column=mart_column, expression=expression,
                     unit=raw.get("unit"), lookback=raw.get("lookback"),
                     sign=raw.get("sign"), pit_semantics=raw.get("pit_semantics"),
                     dsl_unit=dsl_unit,
                     basis_price=basis.get("price", 0), basis_split=basis.get("split", 0),
                     mart=mart)


def compute_catalog_version(paths: list[Path]) -> str:
    h = sha256()
    for path in sorted(paths, key=lambda p: str(p)):
        h.update(Path(path).read_bytes())
    return h.hexdigest()


def load_catalog_dir(directory: Path) -> "YamlFieldCatalog":
    return YamlFieldCatalog(sorted(Path(directory).glob("*.yaml")))
