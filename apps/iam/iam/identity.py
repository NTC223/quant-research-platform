from dataclasses import dataclass
from urllib.parse import quote, unquote


@dataclass(frozen=True)
class Principal:
    sub: str
    username: str
    email: str
    groups: tuple[str, ...]


def parse_groups(raw: str | None) -> tuple[str, ...]:
    out: list[str] = []
    for part in (raw or "").split(","):
        g = part.strip()
        if g and not g.startswith("role:") and g not in out:
            out.append(g)
    return tuple(out)


_SAFE = "".join(chr(c) for c in range(0x21, 0x7F) if chr(c) not in "%,")


def encode_header_value(s: str) -> str:
    return quote(s, safe=_SAFE, encoding="utf-8")


def decode_header_value(s: str) -> str:
    return unquote(s, encoding="utf-8")


def encode_groups(groups: tuple[str, ...]) -> str:
    return ",".join(encode_header_value(g) for g in groups)


def decode_groups(raw: str | None) -> tuple[str, ...]:
    out: list[str] = []
    for part in (raw or "").split(","):
        g = decode_header_value(part).strip()
        if g and g not in out:
            out.append(g)
    return tuple(out)
