from __future__ import annotations

import copy
from typing import Any


def normalize_artifact_outputs(artifact: dict[str, Any], alpha_id: str | int) -> dict[str, Any]:
    aid = str(alpha_id)
    outputs = (artifact.get("dag") or {}).get("outputs") or {}
    prefixes = {name.split(".", 1)[0] for name in outputs if "." in name}
    if not prefixes or prefixes == {aid}:
        return artifact
    if len(prefixes) > 1:
        raise ValueError(f"Artifact của alpha {aid} có nhiều tiền tố output: {sorted(prefixes)}")
    out = copy.deepcopy(artifact)
    out["dag"]["outputs"] = {
        (f"{aid}.{name.split('.', 1)[1]}" if "." in name else name): node
        for name, node in outputs.items()
    }
    return out
