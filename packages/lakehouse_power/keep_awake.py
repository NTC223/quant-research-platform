from dataclasses import dataclass
from datetime import datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re

_DAYS = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}
_SEGMENT = re.compile(r"^(?P<name>[A-Za-z0-9_-]+)=(?P<days>\S+)\s+(?P<start>\d{2}:\d{2})-(?P<end>\d{2}:\d{2})\s+(?P<tz>\S+)$")


@dataclass(frozen=True)
class Window:
    days: frozenset[int]
    start: time
    end: time
    tz: ZoneInfo


def _parse_days(spec: str) -> frozenset[int]:
    days: set[int] = set()
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-", 1)
            ia, ib = _DAYS[a], _DAYS[b]
            if ia > ib:
                raise KeyError(part)
            days.update(range(ia, ib + 1))
        else:
            days.add(_DAYS[part])
    return frozenset(days)


def _parse_segment(seg: str) -> tuple[str, Window]:
    m = _SEGMENT.match(seg)
    if not m:
        raise ValueError(f"KEEP_AWAKE: đoạn sai cú pháp: {seg!r}")
    name = m["name"]
    try:
        window = Window(
            days=_parse_days(m["days"]),
            start=time.fromisoformat(m["start"]),
            end=time.fromisoformat(m["end"]),
            tz=ZoneInfo(m["tz"]),
        )
    except (KeyError, ValueError, ZoneInfoNotFoundError) as e:
        raise ValueError(f"KEEP_AWAKE: đoạn sai ({name}): {seg!r} ({e!r})") from e
    if window.start >= window.end:
        raise ValueError(f"KEEP_AWAKE: đoạn sai ({name}): start phải < end, khung qua nửa đêm không hỗ trợ: {seg!r}")
    return name, window


def parse_keep_awake(spec: str) -> dict[str, Window]:
    out: dict[str, Window] = {}
    for seg in (s.strip() for s in spec.split(";")):
        if not seg:
            continue
        name, window = _parse_segment(seg)
        out[name] = window
    return out


def in_window(w: Window, now: datetime) -> bool:
    local = now.astimezone(w.tz)
    return local.weekday() in w.days and w.start <= local.time() < w.end
