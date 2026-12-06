from __future__ import annotations

from alpha_engine.polars_evaluator import BINARY_DISPATCH, UNARY_DISPATCH


def _infix_symbols_from_source() -> set[str]:
    return set(BINARY_DISPATCH) | set(UNARY_DISPATCH)


def test_dispatch_surface_is_derived_not_hardcoded():
    symbols = _infix_symbols_from_source()
    for expected in ("+", "-", "*", "/", "**", "<", ">", "==", "and", "or", "not"):
        assert expected in symbols, f"evaluate_dag không còn khai báo nhánh {expected!r}"


def test_infix_routes_through_registry_operators():
    from alpha_engine.polars_evaluator import BINARY_DISPATCH, UNARY_DISPATCH
    from alpha_engine.polars_ops import POLARS_OPERATORS
    for op in list(BINARY_DISPATCH.values()) + list(UNARY_DISPATCH.values()):
        assert op in POLARS_OPERATORS


def test_every_infix_symbol_has_a_golden_entry():
    import json
    from pathlib import Path
    from alpha_dsl.registry import OPERATOR_REGISTRY_VERSION

    golden = json.loads(
        (Path(__file__).parent / "operator_semantics_golden.json").read_text())
    captured = set(golden[OPERATOR_REGISTRY_VERSION])
    missing = {
        s for s in _infix_symbols_from_source()
        if not any(key.endswith(f":{s}") for key in captured)
    }
    assert missing == set(), f"Ký hiệu infix không có mục golden: {sorted(missing)}"
