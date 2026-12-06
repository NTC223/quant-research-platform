from dataclasses import dataclass
from urllib.parse import unquote

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class PortalUser:
    sub: str
    username: str
    email: str
    groups: list[str]


def _decode_groups(raw: str | None) -> list[str]:
    groups: list[str] = []
    for part in (raw or "").split(","):
        group = unquote(part, encoding="utf-8").strip()
        if group and group not in groups:
            groups.append(group)
    return groups


async def require_portal_user(request: Request) -> PortalUser:
    headers = request.headers
    sub = unquote(headers.get("X-Auth-Request-User", ""), encoding="utf-8")
    if not sub:
        raise HTTPException(status_code=401, detail="not logged in")
    return PortalUser(
        sub=sub,
        username=unquote(headers.get("X-Auth-Request-Preferred-Username", ""), encoding="utf-8"),
        email=unquote(headers.get("X-Auth-Request-Email", ""), encoding="utf-8"),
        groups=_decode_groups(headers.get("X-Auth-Request-Groups")),
    )
