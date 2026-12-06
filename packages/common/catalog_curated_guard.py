from __future__ import annotations

from pathlib import Path

import yaml

from alpha_dsl.fields import Grain

KEYS = {
    "curated_fields_price_daily": {"date", "security_id", "loaded_at"},
    "curated_fields_vwap_daily": {"date", "security_id", "loaded_at"},
    "curated_fields_fundamental_daily": {"date", "security_id", "loaded_at"},
    "curated_fields_group_daily": {"date", "security_id", "loaded_at"},
    "curated_fields_ratios_daily": {"date", "security_id", "loaded_at"},
    "curated_fields_rolling_daily": {"date", "security_id", "loaded_at"},
    "curated_macro_daily": {"date", "loaded_at"},
}
BASIS_COLUMNS = {
    "curated_fields_price_daily": {"price_basis_factor", "split_basis_factor"},
}
_CURATED_FOR = {
    Grain.MACRO_DAILY: "curated_macro_daily",
}

_REPO_ROOT = Path(__file__).resolve().parents[2]


def check(
    catalog,
    curated_columns: dict[str, set[str]],
    known_gaps: set[str] | frozenset[str] | None = None,
) -> list[str]:
    gaps = known_gaps or frozenset()
    violations: list[str] = []
    declared: dict[str, set[str]] = {m: set() for m in KEYS}
    for spec in catalog.specs().values():
        if spec.expression:
            col = spec.name
        else:
            col = spec.mart_column
        target_mart = getattr(spec, "mart", None) or _CURATED_FOR.get(spec.grain)
        if target_mart:
            declared.setdefault(target_mart, set()).add(col)
        if spec.name in gaps:
            continue

        checked = False
        if target_mart and target_mart in curated_columns:
            checked = True
            if col not in curated_columns[target_mart]:
                violations.append(f"catalog field '{spec.name}' ({spec.grain.value}) not in {target_mart}")

        if not checked:
            mart_for_err = target_mart or _CURATED_FOR.get(spec.grain, "curated")
            violations.append(f"catalog field '{spec.name}' ({spec.grain.value}) not in {mart_for_err}")

    for curated, cols in curated_columns.items():
        orphans = cols - KEYS.get(curated, set()) - BASIS_COLUMNS.get(curated, set()) - declared.get(curated, set())
        for o in sorted(orphans):
            violations.append(f"curated column '{curated}.{o}' has no catalog field")
    return violations
