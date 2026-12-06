from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from iam.catalog import ACTIONS

VERSION = "2026-10-09"
_TOP_KEYS = {"Version", "Statement"}
_STATEMENT_KEYS = {"Sid", "Effect", "Action", "Resource"}
_REQUIRED_STATEMENT_KEYS = ("Effect", "Action", "Resource")
MAX_PATTERN_LEN = 128


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class Decision:
    allowed: bool
    policy: str | None
    statement: str | None
    effect: str | None


def action_matches(pattern: str, action: str) -> bool:
    pattern = re.sub(r"\*+", "*", pattern)
    regex = ".*".join(re.escape(part) for part in pattern.split("*"))
    return re.fullmatch(regex, action, flags=re.IGNORECASE) is not None


def _actions_of(stmt: dict) -> list[str]:
    raw = stmt["Action"]
    return [raw] if isinstance(raw, str) else list(raw)


def validate_document(doc: object) -> None:
    if not isinstance(doc, dict):
        raise PolicyError("policy must be a JSON object")
    extra = set(doc) - _TOP_KEYS
    if extra:
        raise PolicyError(f"unsupported policy keys: {sorted(extra)}")
    if doc.get("Version") != VERSION:
        raise PolicyError(f"Version must be {VERSION!r}")
    statements = doc.get("Statement")
    if not isinstance(statements, list) or not statements:
        raise PolicyError("Statement must be a non-empty list")
    for index, stmt in enumerate(statements):
        if not isinstance(stmt, dict):
            raise PolicyError(f"Statement[{index}] must be an object")
        extra = set(stmt) - _STATEMENT_KEYS
        if extra:
            raise PolicyError(f"Statement[{index}]: unsupported keys {sorted(extra)}")
        for key in _REQUIRED_STATEMENT_KEYS:
            if key not in stmt:
                raise PolicyError(f"Statement[{index}]: missing {key}")
        if stmt["Effect"] not in ("Allow", "Deny"):
            raise PolicyError(f"Statement[{index}]: Effect must be Allow or Deny")
        if stmt["Resource"] not in ("*", ["*"]):
            raise PolicyError(f"Statement[{index}]: Resource must be \"*\" or [\"*\"]")
        raw = stmt["Action"]
        if not (isinstance(raw, str) or (isinstance(raw, list) and all(isinstance(a, str) for a in raw))):
            raise PolicyError(f"Statement[{index}]: Action must be a string or a list of strings")
        actions = _actions_of(stmt)
        if not actions:
            raise PolicyError(f"Statement[{index}]: Action must not be empty")
        for pattern in actions:
            if len(pattern) > MAX_PATTERN_LEN:
                raise PolicyError(f"Statement[{index}]: Action is longer than {MAX_PATTERN_LEN} characters")
            if not any(action_matches(pattern, known) for known in ACTIONS):
                raise PolicyError(f"Statement[{index}]: Action {pattern!r} matches no action in the catalog")


def _statement_id(stmt: dict, index: int) -> str:
    return stmt.get("Sid") or f"#{index}"


def evaluate(policies: Sequence[tuple[str, dict]], action: str) -> Decision:
    for effect in ("Deny", "Allow"):
        for name, doc in policies:
            for index, stmt in enumerate(doc["Statement"]):
                if stmt["Effect"] != effect:
                    continue
                if any(action_matches(p, action) for p in _actions_of(stmt)):
                    return Decision(effect == "Allow", name, _statement_id(stmt, index), effect)
    return Decision(False, None, None, None)
