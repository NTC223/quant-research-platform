from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Generator
import polars as pl

from .entity import ENTITY_KEY

_MODE: ContextVar[str] = ContextVar("nan_handling_mode", default="off")


def current_mode() -> str:
    return _MODE.get()


@contextmanager
def nan_handling_scope(mode: str | None) -> Generator[None, None, None]:
    if mode is None:
        yield
        return
    normalized = str(mode).strip().lower()
    if normalized not in ("on", "off"):
        raise ValueError(f"nan_handling mode must be 'on' or 'off', got '{mode}'")
    token = _MODE.set(normalized)
    try:
        yield
    finally:
        _MODE.reset(token)


def apply_on_rule(ref: str, children: list[Any], expr: pl.Expr) -> pl.Expr:
    return expr
