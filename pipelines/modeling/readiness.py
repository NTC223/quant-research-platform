from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

import yaml
from pyiceberg.expressions import And, EqualTo, GreaterThanOrEqual, NotEqualTo

from common.publication_calendar import CUTOFF_ET, ET_ZONE, SessionCalendar, l2_known_from

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCES_PATH = REPO_ROOT / "configs" / "sources" / "data_sources.yaml"
DEFAULT_MACRO_SEED_PATH = REPO_ROOT / "analytics" / "dbt" / "seeds" / "seed_macro_series.csv"
DEFAULT_CALENDAR_SEED_PATH = REPO_ROOT / "analytics" / "dbt" / "seeds" / "seed_market_calendar.csv"

ENGINE_TABLE_NAMES = frozenset({
    "curated_fields_price_daily",
    "curated_fields_vwap_daily",
    "curated_fields_fundamental_daily",
    "curated_fields_group_daily",
    "curated_fields_ratios_daily",
    "curated_fields_rolling_daily",
    "curated_macro_daily",
    "curated_universe_membership",
    "curated_dim_date",
})


SPARSE_MACRO_SERIES = frozenset({"SP500"})


@dataclass(frozen=True)
class PublicationRule:
    calendar: str
    day_offset: int
    time_et: time
    cadence: str


def load_rules(
    sources_cfg: dict[str, Any] | Path | str | None = None,
    macro_seed_rows: Iterable[dict[str, Any]] | Path | str | None = None,
) -> dict[str, PublicationRule]:
    if sources_cfg is None:
        sources_cfg = DEFAULT_SOURCES_PATH
    if isinstance(sources_cfg, (str, Path)):
        sources_cfg = yaml.safe_load(Path(sources_cfg).read_text(encoding="utf-8"))

    rules: dict[str, PublicationRule] = {}

    sources_map = sources_cfg.get("sources") if isinstance(sources_cfg.get("sources"), dict) else sources_cfg
    for source_name, source in (sources_map or {}).items():
        if not isinstance(source, dict):
            continue
        for endpoint_name, endpoint in (source.get("endpoints") or {}).items():
            if not isinstance(endpoint, dict) or not endpoint.get("enabled", True):
                continue
            pub = endpoint.get("publication")
            if not isinstance(pub, dict):
                continue
            day_offset = int(pub["day_offset"])
            time_val = pub["time_et"]
            time_obj = time.fromisoformat(time_val) if isinstance(time_val, str) else time_val
            cadence = pub.get("cadence", "sparse")
            rules[f"{source_name}.{endpoint_name}"] = PublicationRule(
                calendar="NYSE",
                day_offset=day_offset,
                time_et=time_obj,
                cadence=cadence,
            )

    if macro_seed_rows is None:
        macro_seed_rows = DEFAULT_MACRO_SEED_PATH
    if isinstance(macro_seed_rows, (str, Path)):
        with open(macro_seed_rows, mode="r", encoding="utf-8") as f:
            macro_seed_rows = list(csv.DictReader(f))

    for row in macro_seed_rows:
        series_id = row.get("series_id", "").strip()
        if not series_id:
            continue
        frequency = row.get("frequency", "").strip().lower()
        revisable = str(row.get("revisable", "")).strip().lower() in ("true", "1", "yes")
        if revisable or frequency != "daily":
            continue

        cal_name = row.get("publication_calendar", "").strip().upper()
        day_offset_str = row.get("publication_day_offset", "").strip()
        time_str = row.get("publication_time_et", "").strip()
        if not cal_name or not day_offset_str or not time_str:
            continue

        day_offset = int(day_offset_str)
        time_obj = time.fromisoformat(time_str)
        rules[f"fred.{series_id}"] = PublicationRule(
            calendar=cal_name,
            day_offset=day_offset,
            time_et=time_obj,
            cadence="sparse" if series_id in SPARSE_MACRO_SERIES else "per_session",
        )

    return rules


def pub_of(rule: PublicationRule, business_date: date, cal: SessionCalendar) -> datetime:
    if rule.day_offset == 0:
        pub_date = business_date
    else:
        if rule.calendar == "NYSE" and rule.time_et < CUTOFF_ET:
            pub_date = business_date + timedelta(days=rule.day_offset)
        else:
            pub_date = business_date
            for _ in range(rule.day_offset):
                pub_date = cal.next_business_day(rule.calendar, pub_date)

    return datetime.combine(pub_date, rule.time_et, tzinfo=ET_ZONE)


def next_pub(rule: PublicationRule, after: datetime, cal: SessionCalendar) -> datetime:
    if after.tzinfo is None:
        raise ValueError("after must have timezone info")
    after_et = after.astimezone(ET_ZONE)

    curr = after_et.date() - timedelta(days=7)
    while True:
        if cal.is_business_day(rule.calendar, curr):
            pub_dt = pub_of(rule, curr, cal)
            if pub_dt > after_et:
                return pub_dt
        curr += timedelta(days=1)
        if curr > after_et.date() + timedelta(days=14):
            raise ValueError(f"Could not find next_pub after {after} within 14 days")


def ready_by_time(rule: PublicationRule, pulled_at: datetime, cal: SessionCalendar) -> date:
    np = next_pub(rule, pulled_at, cal)
    l2 = l2_known_from(np, cal)
    return cal.prev_session(l2)


def ready_by_data(rule: PublicationRule, max_business_date: date, cal: SessionCalendar) -> date:
    nb = cal.next_business_day(rule.calendar, max_business_date)
    pub = pub_of(rule, nb, cal)
    l2 = l2_known_from(pub, cal)
    return cal.prev_session(l2)


def endpoint_ready_through(
    rule: PublicationRule,
    pulled_at: datetime,
    max_business_date: date | None,
    cal: SessionCalendar,
) -> date:
    r_time = ready_by_time(rule, pulled_at, cal)
    if rule.cadence == "sparse":
        return r_time
    if max_business_date is None:
        return cal.start_date
    r_data = ready_by_data(rule, max_business_date, cal)
    return min(r_time, r_data)


def _in_scope_keys(scope_keys: Any, series_id: str) -> bool:
    if scope_keys is None:
        return False
    if isinstance(scope_keys, (list, tuple, set, frozenset)):
        return series_id in scope_keys
    if isinstance(scope_keys, str):
        trimmed = scope_keys.strip()
        if trimmed.startswith("["):
            try:
                parsed = json.loads(trimmed)
                if isinstance(parsed, list):
                    return series_id in parsed
            except Exception:
                pass
        parts = [p.strip().strip("'\"") for p in trimmed.split(",") if p.strip()]
        return series_id in parts
    return False


def _to_utc(val: Any) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, str):
        val = datetime.fromisoformat(val)
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    return None


def read_endpoint_inputs(
    catalog: Any,
    rules: dict[str, PublicationRule],
    raw_namespace: str = "raw",
) -> dict[str, tuple[datetime, date | None]]:
    log_tbl = None
    for tbl_id in (f"{raw_namespace}.raw_load_log", "raw_load_log"):
        try:
            log_tbl = catalog.load_table(tbl_id)
            break
        except Exception:
            continue

    if log_tbl is None:
        return {}

    scan_obj = log_tbl.scan()
    if hasattr(scan_obj, "to_arrow"):
        arrow_tbl = scan_obj.to_arrow()
        log_rows = arrow_tbl.to_pylist() if hasattr(arrow_tbl, "to_pylist") else list(arrow_tbl)
    elif hasattr(scan_obj, "to_pylist"):
        log_rows = scan_obj.to_pylist()
    else:
        log_rows = list(scan_obj)

    out: dict[str, tuple[datetime, date | None]] = {}

    for rule_key, rule in rules.items():
        if rule_key.startswith("fred."):
            series_id = rule_key.split(".", 1)[1]
            matching = [
                r for r in log_rows
                if r.get("source") == "fred" and _in_scope_keys(r.get("scope_keys"), series_id)
            ]
        else:
            src, ep = rule_key.split(".", 1)
            matching = [
                r for r in log_rows
                if r.get("source") == src and r.get("endpoint") == ep
            ]

        if not matching:
            continue

        latest_row = max(
            matching,
            key=lambda r: _to_utc(r.get("pulled_at") or r.get("applied_at")) or datetime.min.replace(tzinfo=timezone.utc),
        )
        pulled_at = _to_utc(latest_row.get("pulled_at") or latest_row.get("applied_at"))
        if pulled_at is None:
            continue

        max_b_date: date | None = None
        if rule.cadence == "per_session":
            if rule_key == "sharadar.stocks":
                raw_tbl_name = "raw_sharadar_stocks"
            elif rule_key == "sharadar.daily":
                raw_tbl_name = "raw_sharadar_daily"
            elif rule_key == "alpaca.daily_bars":
                raw_tbl_name = "raw_alpaca_daily_bars"
            elif rule_key.startswith("fred."):
                raw_tbl_name = "raw_fred_series_observations"
            else:
                raw_tbl_name = f"raw_{rule_key.replace('.', '_')}"

            raw_tbl = None
            for tbl_id in (f"{raw_namespace}.{raw_tbl_name}", raw_tbl_name):
                try:
                    raw_tbl = catalog.load_table(tbl_id)
                    break
                except Exception:
                    continue

            if raw_tbl is not None:
                cutoff = pulled_at.date() - timedelta(days=60)
                cutoff_iso = cutoff.isoformat()

                try:
                    if rule_key.startswith("fred."):
                        series_id = rule_key.split(".", 1)[1]
                        scan = raw_tbl.scan(
                            selected_fields=("date", "value", "series_id"),
                            row_filter=And(
                                EqualTo("series_id", series_id),
                                GreaterThanOrEqual("date", cutoff_iso),
                                NotEqualTo("value", "."),
                            ),
                        )
                    else:
                        scan = raw_tbl.scan(
                            selected_fields=("date",),
                            row_filter=GreaterThanOrEqual("date", cutoff_iso),
                        )

                    if hasattr(scan, "to_arrow"):
                        arrow_t = scan.to_arrow()
                        data_rows = arrow_t.to_pylist() if hasattr(arrow_t, "to_pylist") else list(arrow_t)
                    elif hasattr(scan, "to_pylist"):
                        data_rows = scan.to_pylist()
                    else:
                        data_rows = list(scan)

                    dates: list[date] = []
                    for dr in data_rows:
                        if rule_key.startswith("fred."):
                            if dr.get("series_id") != series_id:
                                continue
                            val = dr.get("value")
                            if val is None or str(val).strip() in (".", ""):
                                continue
                        d_val = dr.get("date")
                        if d_val is None:
                            continue
                        if isinstance(d_val, str):
                            d_val = date.fromisoformat(d_val)
                        if isinstance(d_val, datetime):
                            d_val = d_val.date()
                        dates.append(d_val)

                    if dates:
                        max_b_date = max(dates)
                except Exception:
                    max_b_date = None

        out[rule_key] = (pulled_at, max_b_date)

    return out


def family_endpoints(
    manifest: dict[str, Any],
    rules: dict[str, PublicationRule] | None = None,
) -> dict[str, frozenset[str]]:
    if rules is None:
        rules = load_rules()

    nodes = manifest.get("nodes", {})
    sources = manifest.get("sources", {})

    fred_series_rules = frozenset(k for k in rules if k.startswith("fred."))

    def _resolve_source_endpoints(source_id: str) -> set[str]:
        source_node = sources.get(source_id)
        if source_node and isinstance(source_node, dict):
            src_tbl = source_node.get("name", "")
        else:
            src_tbl = source_id.split(".")[-1]

        if src_tbl == "raw_fred_series_observations":
            return set(fred_series_rules)
        if src_tbl.startswith("raw_sharadar_"):
            return {f"sharadar.{src_tbl[len('raw_sharadar_'):]}"}
        if src_tbl.startswith("raw_alpaca_"):
            return {f"alpaca.{src_tbl[len('raw_alpaca_'):]}"}
        if src_tbl.startswith("sharadar_"):
            return {f"sharadar.{src_tbl[len('sharadar_'):]}"}
        if src_tbl.startswith("alpaca_"):
            return {f"alpaca.{src_tbl[len('alpaca_'):]}"}
        return set()

    target_nodes: list[tuple[str, dict[str, Any]]] = []
    has_explicit_engine_table = any(
        n.get("name") in ENGINE_TABLE_NAMES or n.get("alias") in ENGINE_TABLE_NAMES
        for n in nodes.values() if isinstance(n, dict)
    )

    for unique_id, node in nodes.items():
        if not isinstance(node, dict):
            continue
        name = node.get("name", "")
        alias = node.get("alias", name)
        if has_explicit_engine_table:
            if name in ENGINE_TABLE_NAMES or alias in ENGINE_TABLE_NAMES:
                target_nodes.append((alias or name, node))
        else:
            target_nodes.append((alias or name, node))

    out: dict[str, frozenset[str]] = {}

    for tbl_name, target_node in target_nodes:
        visited: set[str] = set()
        queue: list[str] = list((target_node.get("depends_on") or {}).get("nodes") or [])
        found_endpoints: set[str] = set()

        while queue:
            dep_id = queue.pop(0)
            if dep_id in visited:
                continue
            visited.add(dep_id)

            if dep_id.startswith("source.") or dep_id in sources or dep_id.startswith("raw_"):
                found_endpoints.update(_resolve_source_endpoints(dep_id))
            elif dep_id in nodes:
                dep_node = nodes[dep_id]
                queue.extend((dep_node.get("depends_on") or {}).get("nodes") or [])
            else:
                for n_id, n in nodes.items():
                    if n.get("name") == dep_id or n.get("alias") == dep_id:
                        queue.extend((n.get("depends_on") or {}).get("nodes") or [])
                        break

        out[tbl_name] = frozenset(found_endpoints)

    return out


def family_ready_through(
    family_endpoints_map: dict[str, frozenset[str]],
    endpoint_ready: dict[str, date],
    rules: dict[str, PublicationRule] | None = None,
) -> dict[str, date]:
    out: dict[str, date] = {}
    for table_name, eps in family_endpoints_map.items():
        if not eps:
            continue
        required_eps = [ep for ep in eps if rules is None or ep in rules]
        if not required_eps:
            continue
        if any(ep not in endpoint_ready for ep in required_eps):
            continue
        out[table_name] = min(endpoint_ready[ep] for ep in required_eps)
    return out

