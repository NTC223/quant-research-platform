from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
from typing import Any

import yaml

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "universes" / "universe.yaml"
DEFAULT_SOURCES = Path(__file__).resolve().parents[2] / "configs" / "sources" / "data_sources.yaml"
_WHERE_KEYS = {"source_table", "category"}
_WHERE_NOT_KEYS = {"siccode"}
_MEMBERSHIP_KEYS = {"min_price", "min_market_cap_usd", "baskets", "sp500"}
_BASKET_KEYS = {"column", "top_n", "exit_rank", "window_days", "rebalance"}
_REBALANCE = {"daily", "monthly", "quarterly"}
_SP500_KEYS = {"column", "apply_floors", "candidates_only", "drop_assumed_before_first_snapshot"}


def _baskets(membership: dict[str, Any]) -> list[dict[str, Any]]:
    raw = membership.get("baskets")
    if not isinstance(raw, dict) or "TOP3000" not in raw:
        raise ValueError("universe membership.baskets must be a mapping that includes TOP3000")
    out = []
    for name in ["TOP3000", *[n for n in raw if n != "TOP3000"]]:
        body = raw[name]
        if not isinstance(body, dict) or set(body) != _BASKET_KEYS:
            raise ValueError(f"basket {name}: need exactly {sorted(_BASKET_KEYS)}")
        top_n, exit_rank, window = int(body["top_n"]), int(body["exit_rank"]), int(body["window_days"])
        column = str(body["column"])
        if not column.startswith("in_top") or top_n < 1 or exit_rank < top_n or window < 1 or body["rebalance"] not in _REBALANCE:
            raise ValueError(f"basket {name}: bad values {body}")
        out.append({"column": column, "top_n": top_n, "exit_rank": exit_rank, "window_days": window,
                    "rebalance": str(body["rebalance"])})
    return out


def _sp500(membership: dict[str, Any]) -> dict[str, Any]:
    raw = membership.get("sp500")
    if not isinstance(raw, dict) or set(raw) != _SP500_KEYS:
        raise ValueError(f"universe membership.sp500: need exactly {sorted(_SP500_KEYS)}")
    column = str(raw["column"])
    if not column.startswith("in_top"):
        raise ValueError(f"universe membership.sp500: column must start with in_top: {column}")
    for key in ("apply_floors", "candidates_only", "drop_assumed_before_first_snapshot"):
        val = raw[key]
        if not isinstance(val, bool):
            raise ValueError(f"universe membership.sp500.{key} must be a boolean, got {val!r}")
    return {
        "column": column,
        "apply_floors": raw["apply_floors"],
        "candidates_only": raw["candidates_only"],
        "drop_assumed_before_first_snapshot": raw["drop_assumed_before_first_snapshot"],
    }


def build_vars(universe: dict[str, Any]) -> dict[str, Any]:
    rule = universe.get("rule") or {}
    where = rule.get("where") or {}
    where_not = rule.get("where_not") or {}
    unknown = sorted(set(where) - _WHERE_KEYS) + sorted(f"where_not.{key}" for key in set(where_not) - _WHERE_NOT_KEYS)
    if unknown:
        raise ValueError(f"universe rule has condition(s) the dbt macro cannot express: {unknown}")
    if not where.get("source_table"):
        raise ValueError("universe rule needs where.source_table")
    if not where.get("category"):
        raise ValueError("universe rule needs a non-empty where.category list")
    if not universe.get("window_years"):
        raise ValueError("universe needs window_years")
    membership = universe.get("membership")
    if not isinstance(membership, dict) or set(membership) != _MEMBERSHIP_KEYS:
        raise ValueError(f"universe needs a membership block with exactly {sorted(_MEMBERSHIP_KEYS)}")
    min_price, min_cap = float(membership["min_price"]), float(membership["min_market_cap_usd"])
    if min_price < 0 or min_cap < 0:
        raise ValueError("universe membership: need non-negative floors")
    baskets = _baskets(membership)
    sp500 = _sp500(membership)
    out = {
        "universe": {
            "source_table": str(where["source_table"]),
            "category": [str(value) for value in where["category"]],
            "excluded_siccodes": [int(value) for value in where_not.get("siccode", [])],
            "window_years": int(universe["window_years"]),
        },
        "universe_baskets": baskets,
        "universe_sp500": sp500,
        "universe_top_n": baskets[0]["top_n"],
        "universe_exit_rank": baskets[0]["exit_rank"],
        "universe_adv_window_days": baskets[0]["window_days"],
        "universe_min_price": min_price,
        "universe_min_market_cap": min_cap,
    }
    if "benchmark" in universe:
        out["benchmark"] = str(universe["benchmark"])
    return out


def build_window_vars(sources_config: dict[str, Any]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for source_name, source in (sources_config.get("sources") or {}).items():
        for endpoint_name, endpoint in (source.get("endpoints") or {}).items():
            window = ((endpoint.get("modes") or {}).get("incremental") or {}).get("window") or endpoint.get("window")
            if not window:
                continue
            days = window.get("settle_window_days")
            if not isinstance(days, int) or isinstance(days, bool) or days <= 0:
                raise ValueError(f"{source_name}.{endpoint_name}: settle_window_days phải là số nguyên > 0, nhận {days!r}")
            out.setdefault(source_name, {})[endpoint_name] = days
    return out


_TIME_ET_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_SOURCES_REQUIRING_PUBLICATION = {"sharadar", "alpaca"}


def build_publication_vars(sources: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    sources_map = sources.get("sources") if isinstance(sources.get("sources"), dict) else sources
    for source_name, source in (sources_map or {}).items():
        if not isinstance(source, dict):
            continue
        for endpoint_name, endpoint in (source.get("endpoints") or {}).items():
            if not isinstance(endpoint, dict):
                continue
            enabled = endpoint.get("enabled", True)
            if not enabled:
                continue
            pub = endpoint.get("publication")
            if source_name in _SOURCES_REQUIRING_PUBLICATION and pub is None:
                raise ValueError(
                    f"endpoint enabled {source_name}.{endpoint_name} thiếu khoá 'publication'"
                )
            if pub is None:
                continue
            if not isinstance(pub, dict) or not ({"day_offset", "time_et"} <= set(pub) <= {"day_offset", "time_et", "cadence"}):
                raise ValueError(
                    f"{source_name}.{endpoint_name}: publication phải là mapping có đúng day_offset và time_et (tuỳ chọn cadence), nhận {pub!r}"
                )
            day_offset = pub["day_offset"]
            if not isinstance(day_offset, int) or isinstance(day_offset, bool) or day_offset not in (0, 1):
                raise ValueError(
                    f"{source_name}.{endpoint_name}: publication.day_offset phải là int 0 hoặc 1, nhận {day_offset!r}"
                )
            time_et = pub["time_et"]
            if not isinstance(time_et, str) or not _TIME_ET_RE.match(time_et):
                raise ValueError(
                    f"{source_name}.{endpoint_name}: publication.time_et phải khớp HH:MM 00:00-23:59 hai chữ số, nhận {time_et!r}"
                )
            if "cadence" in pub:
                cadence = pub["cadence"]
                if cadence not in ("per_session", "sparse"):
                    raise ValueError(
                        f"{source_name}.{endpoint_name}: publication.cadence phải là 'per_session' hoặc 'sparse', nhận {cadence!r}"
                    )
            out[f"{source_name}.{endpoint_name}"] = {
                "day_offset": day_offset,
                "time_et": time_et,
            }
    return out


_EXTRA_KEYS = {"recompute_from", "rewrite_floors"}
_MONTH_START = re.compile(r"^\d{4}-\d{2}-01$")


def parse_extra_vars(payload: str) -> dict[str, Any]:
    extra = json.loads(payload or "{}")
    if not isinstance(extra, dict) or set(extra) - _EXTRA_KEYS:
        raise ValueError(f"--extra-vars chỉ nhận {sorted(_EXTRA_KEYS)}, nhận {extra!r}")
    if "recompute_from" in extra and not _MONTH_START.match(str(extra["recompute_from"])):
        raise ValueError(f"recompute_from phải là YYYY-MM-01, nhận {extra['recompute_from']!r}")
    for source, endpoints in (extra.get("rewrite_floors") or {}).items():
        for endpoint, day in endpoints.items():
            if not _MONTH_START.match(str(day)):
                raise ValueError(f"rewrite_floors.{source}.{endpoint} phải là YYYY-MM-01, nhận {day!r}")
    return extra


def main() -> None:
    parser = argparse.ArgumentParser(description="In biến `universe` và `settle_window_days` của dbt dưới dạng JSON.")
    parser.add_argument("--universe-config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--sources-config", default=str(DEFAULT_SOURCES))
    parser.add_argument("--extra-vars", default="{}")
    args = parser.parse_args()
    universe = yaml.safe_load(Path(args.universe_config).read_text(encoding="utf-8"))
    sources = yaml.safe_load(Path(args.sources_config).read_text(encoding="utf-8"))
    vars_out = build_vars(universe)
    vars_out["settle_window_days"] = build_window_vars(sources)
    vars_out["publication"] = build_publication_vars(sources)
    vars_out.update(parse_extra_vars(args.extra_vars))
    print(json.dumps(vars_out, ensure_ascii=False))


if __name__ == "__main__":
    main()
