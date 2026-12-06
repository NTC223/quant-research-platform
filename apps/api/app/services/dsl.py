from datetime import datetime, timezone
from hashlib import sha256

from alpha_dsl import DSL_VERSION, OPERATOR_REGISTRY_VERSION, compile_alpha
from alpha_dsl.errors import AlphaDSLError

from app.deps.catalog import get_catalog, get_catalog_version, get_registry


def current_fingerprint(raw_code: str) -> dict:
    return {
        "dsl_version": DSL_VERSION,
        "operator_registry_version": OPERATOR_REGISTRY_VERSION,
        "catalog_version": get_catalog_version(),
        "source_hash": sha256(raw_code.encode("utf-8")).hexdigest(),
    }


def extract_unit_warnings(parameters: dict | None) -> list[dict]:
    artifact = (parameters or {}).get("artifact")
    if not isinstance(artifact, dict):
        return []
    return [d for d in (artifact.get("diagnostics") or [])
            if isinstance(d, dict) and d.get("severity") == "warning"]


def compile_and_wrap(raw_code: str, alpha_id: str) -> dict:
    fp = current_fingerprint(raw_code)
    now = datetime.now(timezone.utc).isoformat()
    try:
        art = compile_alpha(
            raw_code,
            alpha_id=alpha_id,
            field_catalog=get_catalog(),
            operator_registry=get_registry(),
        )
    except AlphaDSLError as e:
        return {
            "diagnostics": [e.to_diagnostic()],
            "warnings": [],
            "is_valid": False,
            "fingerprint": fp,
            "compiled_at": now,
        }
    art_dict = art.to_dict()
    return {
        "artifact": art_dict,
        "diagnostics": [],
        "warnings": extract_unit_warnings({"artifact": art_dict}),
        "is_valid": True,
        "fingerprint": fp,
        "compiled_at": now,
    }


class GateError(Exception):
    def __init__(self, diagnostics: list[dict]):
        self.diagnostics = diagnostics
        super().__init__("alpha is invalid")


async def ensure_fresh_valid(conn, alpha) -> dict:
    stored = getattr(alpha, "code", None) or {}
    if stored.get("fingerprint") != current_fingerprint(alpha.raw_code):
        wrapped = compile_and_wrap(
            alpha.raw_code, alpha_id=str(alpha.id)
        )
        import json
        await conn.execute(
            "UPDATE research.alpha SET compiled_artifact = $2, updated_at = NOW() WHERE id = $1",
            alpha.id,
            json.dumps(wrapped),
        )
        stored = wrapped
    if not stored.get("is_valid"):
        raise GateError(stored.get("diagnostics", []))
    return stored
