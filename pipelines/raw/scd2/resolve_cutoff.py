from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
import yaml

if TYPE_CHECKING:
    from pipelines.raw.scd2.units import Delivery

DEFAULT_CONFIG_PATH = Path("configs/airflow/slots.yaml")


@dataclass(frozen=True)
class SlotDescriptor:
    slot_id: str
    run_time_et: time
    weekdays: tuple[int, ...]
    source: str
    endpoints: tuple[str, ...]
    series: tuple[str, ...]


def load_slot_descriptors(config_path: str | Path | None = None) -> list[SlotDescriptor]:
    if config_path is None:
        if DEFAULT_CONFIG_PATH.is_file():
            path = DEFAULT_CONFIG_PATH
        else:
            fallback = Path("/workspace/configs/airflow/slots.yaml")
            if fallback.is_file():
                path = fallback
            else:
                repo_path = Path(__file__).resolve().parents[3] / "configs" / "airflow" / "slots.yaml"
                if repo_path.is_file():
                    path = repo_path
                else:
                    raise FileNotFoundError(f"Không tìm thấy cấu hình slots tại {DEFAULT_CONFIG_PATH}")
    else:
        path = Path(config_path)

    with open(path, "r", encoding="utf-8") as f:
        raw_data = yaml.safe_load(f)

    if isinstance(raw_data, dict) and "slots" in raw_data:
        items = raw_data["slots"]
    elif isinstance(raw_data, list):
        items = raw_data
    else:
        items = []

    slots: list[SlotDescriptor] = []
    for item in items:
        run_time_raw = item["run_time_et"]
        if isinstance(run_time_raw, str):
            run_time = time.fromisoformat(run_time_raw)
        elif isinstance(run_time_raw, int):
            run_time = time(run_time_raw // 60, run_time_raw % 60)
        elif isinstance(run_time_raw, time):
            run_time = run_time_raw
        else:
            raise ValueError(f"Invalid run_time_et: {run_time_raw}")

        slots.append(
            SlotDescriptor(
                slot_id=item["slot_id"],
                run_time_et=run_time,
                weekdays=tuple(item.get("weekdays") or ()),
                source=item["source"],
                endpoints=tuple(item.get("endpoints") or ()),
                series=tuple(item.get("series") or ()),
            )
        )
    return slots


def resolve_cutoff(
    run_date: date,
    slot_id: str,
    slots: list[SlotDescriptor] | None = None,
) -> date:
    if slot_id == "manual":
        return run_date

    if slots is None:
        slots = load_slot_descriptors()

    slot = next((s for s in slots if s.slot_id == slot_id), None)
    if slot is None:
        raise ValueError(f"Slot {slot_id} không tồn tại trong danh sách slots")

    if "tickers" in slot.endpoints:
        return run_date

    if slot.source == "sharadar":
        tickers_slot = next((s for s in slots if "tickers" in s.endpoints), None)
        if tickers_slot is not None and slot.run_time_et < tickers_slot.run_time_et:
            return run_date - timedelta(days=1)

    raise ValueError(
        f"Slot {slot_id} (source={slot.source}) không hợp lệ để tra permaticker hoặc sau giờ tickers"
    )


def unit_cutoff(unit: list[Delivery], slots: list[SlotDescriptor] | None = None) -> date:
    if not unit:
        raise ValueError("Đơn vị rỗng, không thể tính cutoff")

    if slots is None:
        slots = load_slot_descriptors()

    return max(resolve_cutoff(d.run_date, d.slot_id, slots) for d in unit)


def dependent_tables(contracts_root: str | Path = "contracts/raw") -> list[str]:
    root = Path(contracts_root)
    result: set[str] = set()

    paths = [root] if root.is_file() else sorted(root.glob("**/*.yaml"))
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8") as f:
                contract = yaml.safe_load(f)
            if not isinstance(contract, dict):
                continue
            scd2_cfg = contract.get("scd2") or {}
            if scd2_cfg.get("resolve") or contract.get("resolve"):
                target = contract.get("target_table")
                if target:
                    name = str(target).split(".")[-1]
                else:
                    name = str(contract.get("dataset") or "")
                if name:
                    result.add(name)
        except Exception:
            continue

    return sorted(result)
