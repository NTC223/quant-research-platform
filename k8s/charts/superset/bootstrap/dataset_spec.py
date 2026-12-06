from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

_PERIOD_FILTERS = {
    "quarterly": "period <> 'FY'",
    "annual": "period = 'FY'",
}


@dataclass(frozen=True)
class Metric:
    name: str
    expression: str
    verbose_name: str


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    description: str
    sql: str
    main_dttm_col: str
    reference_count_sql: str
    metrics: tuple[Metric, ...]


def _reference_sql(entry: Mapping[str, Any]) -> str:
    override = entry.get("reference_count_sql")
    if override:
        return str(override).strip()
    fact = entry["fact"]
    where = "is_current"
    period = entry.get("period_filter")
    if period:
        if period not in _PERIOD_FILTERS:
            raise ValueError(f"{entry['name']}: period_filter phải là {sorted(_PERIOD_FILTERS)}, nhận {period!r}")
        where += f" AND {_PERIOD_FILTERS[period]}"
    return f"SELECT count(*) FROM {fact} WHERE {where}"


def load_specs(root: Path) -> list[DatasetSpec]:
    root = Path(root)
    doc = yaml.safe_load((root / "datasets.yaml").read_text(encoding="utf-8"))
    entries = doc.get("datasets") or []
    sql_dir = root / "datasets"

    names = [e["name"] for e in entries]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ValueError(f"tên dataset trùng trong datasets.yaml: {dupes}")

    on_disk = {p.stem for p in sql_dir.glob("*.sql")} if sql_dir.is_dir() else set()
    missing = [n for n in names if n not in on_disk]
    if missing:
        raise ValueError(f"thiếu file SQL cho dataset: {missing}")
    orphans = sorted(on_disk - set(names))
    if orphans:
        raise ValueError(f"file SQL không có trong datasets.yaml: {orphans}")

    specs: list[DatasetSpec] = []
    for e in entries:
        sql = (sql_dir / f"{e['name']}.sql").read_text(encoding="utf-8").strip()
        if ";" in sql:
            raise ValueError(f"{e['name']}: SQL dataset không được chứa ';'")
        metrics = tuple(
            Metric(name=m["name"], expression=m["expression"], verbose_name=m["verbose_name"])
            for m in e.get("metrics") or []
        )
        specs.append(
            DatasetSpec(
                name=e["name"],
                description=str(e.get("description") or "").strip(),
                sql=sql,
                main_dttm_col=e["main_dttm_col"],
                reference_count_sql=_reference_sql(e),
                metrics=metrics,
            )
        )
    return specs


def _differs(spec: DatasetSpec, current: Mapping[str, Any]) -> bool:
    if (current.get("sql") or "").strip() != spec.sql:
        return True
    if (current.get("description") or "") != spec.description:
        return True
    if current.get("main_dttm_col") != spec.main_dttm_col:
        return True
    existing_metrics = current.get("metrics") or {}
    for m in spec.metrics:
        cur = existing_metrics.get(m.name)
        if cur is None:
            return True
        if cur.get("expression") != m.expression or cur.get("verbose_name") != m.verbose_name:
            return True
    return False


def plan_changes(
    specs: list[DatasetSpec], existing: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str]]:
    plan: list[tuple[str, str]] = []
    for spec in specs:
        current = existing.get(spec.name)
        if current is None:
            plan.append(("create", spec.name))
        elif _differs(spec, current):
            plan.append(("update", spec.name))
        else:
            plan.append(("keep", spec.name))
    return plan
