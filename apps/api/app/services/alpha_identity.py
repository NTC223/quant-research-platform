from typing import Any

from app.schemas.alpha import SimulationSettings


def complete_settings(settings: dict[str, Any] | None) -> dict[str, Any]:
    raw = settings or {}
    return SimulationSettings(**raw).model_dump(mode="json")
