from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterable
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCES_PATH = REPO_ROOT / "configs" / "sources" / "data_sources.yaml"
DEFAULT_MACRO_SEED_PATH = REPO_ROOT / "analytics" / "dbt" / "seeds" / "seed_macro_series.csv"
DEFAULT_SLOTS_YAML_PATH = REPO_ROOT / "configs" / "airflow" / "slots.yaml"


@dataclass(frozen=True)
class Slot:
    slot_id: str
    run_time_et: time
    weekdays: tuple[int, ...]
    source: str
    endpoints: tuple[str, ...]
    series: tuple[str, ...]


def build_slots(
    sources_cfg: dict[str, Any] | Path | str | None = None,
    macro_seed_rows: Iterable[dict[str, Any]] | Path | str | None = None,
) -> list[Slot]:
    if sources_cfg is None:
        sources_cfg = DEFAULT_SOURCES_PATH
    if isinstance(sources_cfg, (str, Path)):
        sources_path = Path(sources_cfg)
        if not sources_path.is_file():
            fallback_sources = Path("/workspace/configs/sources/data_sources.yaml")
            if fallback_sources.is_file():
                sources_path = fallback_sources
        if sources_path.is_file():
            sources_cfg = yaml.safe_load(sources_path.read_text(encoding="utf-8")) or {}
        else:
            sources_cfg = {}

    sources_map = sources_cfg.get("sources") if isinstance(sources_cfg.get("sources"), dict) else sources_cfg

    endpoint_groups: dict[tuple[str, time, tuple[int, ...]], list[tuple[str, str | None]]] = {}

    for source_name, source in (sources_map or {}).items():
        if not isinstance(source, dict) or source_name == "fred":
            continue
        for endpoint_name, endpoint in (source.get("endpoints") or {}).items():
            if not isinstance(endpoint, dict) or not endpoint.get("enabled", True):
                continue
            pub = endpoint.get("publication")
            if not isinstance(pub, dict):
                continue
            pub_time_raw = pub.get("time_et")
            if not pub_time_raw:
                continue
            if isinstance(pub_time_raw, str):
                pub_time = time.fromisoformat(pub_time_raw)
            elif isinstance(pub_time_raw, time):
                pub_time = pub_time_raw
            else:
                continue

            day_offset = int(pub.get("day_offset", 0))

            pull = endpoint.get("pull")
            pull_map = pull if isinstance(pull, dict) else {}
            pull_time_raw = pull_map.get("time_et")
            if pull_time_raw:
                if isinstance(pull_time_raw, str):
                    run_time_et = time.fromisoformat(pull_time_raw)
                elif isinstance(pull_time_raw, time):
                    run_time_et = pull_time_raw
                else:
                    raise ValueError(f"Invalid pull.time_et: {pull_time_raw}")
            else:
                pub_dt = datetime.combine(date(2000, 1, 1), pub_time)
                run_dt = pub_dt + timedelta(minutes=15)
                run_time_et = run_dt.time()

            if day_offset == 1 and run_time_et < time(6, 0):
                weekdays = (2, 3, 4, 5, 6)
            else:
                weekdays = (1, 2, 3, 4, 5)

            pull_slot_id = pull_map.get("slot_id")
            if pull_slot_id is not None:
                pull_slot_id = str(pull_slot_id)

            key = (source_name, run_time_et, weekdays)
            endpoint_groups.setdefault(key, []).append((endpoint_name, pull_slot_id))

    if macro_seed_rows is None:
        macro_seed_rows = DEFAULT_MACRO_SEED_PATH
    if isinstance(macro_seed_rows, (str, Path)):
        macro_path = Path(macro_seed_rows)
        if not macro_path.is_file():
            fallback_macro = Path("/workspace/analytics/dbt/seeds/seed_macro_series.csv")
            if fallback_macro.is_file():
                macro_path = fallback_macro
        if macro_path.is_file():
            with open(macro_path, mode="r", encoding="utf-8") as f:
                macro_seed_rows = list(csv.DictReader(f))
        else:
            macro_seed_rows = []

    seen_series_slot: dict[str, str] = {}
    fred_groups: dict[tuple[time, tuple[int, ...]], list[str]] = {}

    for row in macro_seed_rows:
        series_id = row.get("series_id", "").strip()
        if not series_id:
            continue
        pub_time_str = row.get("publication_time_et", "").strip()
        if not pub_time_str:
            continue
        pub_time = time.fromisoformat(pub_time_str)
        pub_dt = datetime.combine(date(2000, 1, 1), pub_time)
        run_dt = pub_dt + timedelta(minutes=15)
        run_time_et = run_dt.time()

        slot_id = f"fred_{run_time_et.strftime('%H%M')}"
        if series_id in seen_series_slot and seen_series_slot[series_id] != slot_id:
            raise ValueError(
                f"Series FRED '{series_id}' trùng hai slot: '{seen_series_slot[series_id]}' và '{slot_id}'"
            )
        seen_series_slot[series_id] = slot_id

        weekdays = (1, 2, 3, 4, 5)
        fred_groups.setdefault((run_time_et, weekdays), []).append(series_id)

    slots: list[Slot] = []

    for (source_name, run_time_et, weekdays), ep_entries in endpoint_groups.items():
        endpoints = [ep_name for ep_name, _ in ep_entries]
        declared_slot_ids = {sid for _, sid in ep_entries if sid is not None}
        if len(declared_slot_ids) > 1:
            raise ValueError(
                f"Các endpoint trong cùng nhóm ({source_name}, {run_time_et.strftime('%H%M')}, {weekdays}) "
                f"có slot_id khác nhau: {sorted(declared_slot_ids)}"
            )
        if declared_slot_ids:
            slot_id = next(iter(declared_slot_ids))
        else:
            slot_id = f"{source_name}_{run_time_et.strftime('%H%M')}"

        slots.append(
            Slot(
                slot_id=slot_id,
                run_time_et=run_time_et,
                weekdays=weekdays,
                source=source_name,
                endpoints=tuple(sorted(endpoints)),
                series=(),
            )
        )

    for (run_time_et, weekdays), series_list in fred_groups.items():
        slot_id = f"fred_{run_time_et.strftime('%H%M')}"
        slots.append(
            Slot(
                slot_id=slot_id,
                run_time_et=run_time_et,
                weekdays=weekdays,
                source="fred",
                endpoints=("series_observations",),
                series=tuple(sorted(set(series_list))),
            )
        )

    slots.sort(key=lambda s: (s.run_time_et, s.source))
    return slots


class _SlotDumper(yaml.SafeDumper):
    pass


class _QuotedStr(str):
    pass


_SlotDumper.add_representer(
    _QuotedStr,
    lambda dumper, data: dumper.represent_scalar("tag:yaml.org,2002:str", data, style='"'),
)


def slot_to_dict(slot: Slot) -> dict[str, Any]:
    return {
        "slot_id": slot.slot_id,
        "run_time_et": _QuotedStr(slot.run_time_et.strftime("%H:%M")),
        "weekdays": list(slot.weekdays),
        "source": slot.source,
        "endpoints": list(slot.endpoints),
        "series": list(slot.series),
    }


def slot_from_dict(item: dict[str, Any]) -> Slot:
    run_time_raw = item["run_time_et"]
    if isinstance(run_time_raw, str):
        run_time = time.fromisoformat(run_time_raw)
    elif isinstance(run_time_raw, int):
        run_time = time(run_time_raw // 60, run_time_raw % 60)
    elif isinstance(run_time_raw, time):
        run_time = run_time_raw
    else:
        raise ValueError(f"Invalid run_time_et: {run_time_raw}")

    return Slot(
        slot_id=item["slot_id"],
        run_time_et=run_time,
        weekdays=tuple(item.get("weekdays") or ()),
        source=item["source"],
        endpoints=tuple(item.get("endpoints") or ()),
        series=tuple(item.get("series") or ()),
    )


def dump_slots(slots: list[Slot], output_path: Path | str) -> None:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = [slot_to_dict(s) for s in slots]
    content = yaml.dump(data, Dumper=_SlotDumper, sort_keys=False)
    target.write_text(content, encoding="utf-8")


def load_slots_from_yaml(path: Path | str) -> list[Slot]:
    p = Path(path)
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or []
    if isinstance(raw, dict) and "slots" in raw:
        items = raw["slots"]
    elif isinstance(raw, list):
        items = raw
    else:
        items = []

    return [slot_from_dict(item) for item in items]


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Sinh và xuất danh sách slot công bố.")
    parser.add_argument(
        "--write",
        nargs="?",
        const=str(DEFAULT_SLOTS_YAML_PATH),
        default=None,
        help="Đường dẫn file YAML xuất danh sách slot (mặc định: configs/airflow/slots.yaml).",
    )
    args = parser.parse_args(argv)

    slots = build_slots()
    if args.write is not None:
        target = Path(args.write)
        if not target.is_absolute():
            target = REPO_ROOT / target
        dump_slots(slots, target)
        print(f"Đã ghi {len(slots)} slots vào {target}")
    else:
        for s in slots:
            print(f"{s.slot_id}: {s.run_time_et.strftime('%H:%M')} {s.source} endpoints={s.endpoints} series={s.series}")


if __name__ == "__main__":
    main()
