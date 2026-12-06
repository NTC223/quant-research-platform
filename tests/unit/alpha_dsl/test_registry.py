from __future__ import annotations

from alpha_dsl import OperatorRegistry, compile_alpha


def test_registry_declares_sixty_five_operators():
    names = OperatorRegistry().names()
    assert len(names) == 65
    assert "ts_decay_linear" in names
    assert "ts_step" in names
    assert "pasteurize" in names
    assert "is_nan" in names
    assert "less" in names
    assert "greater" in names


def test_ts_decay_linear_compiles_from_dsl():
    artifact = compile_alpha("ts_decay_linear(close, 5)")
    assert artifact.operator_registry_version == "0.25.0"


def test_pasteurize_is_arity_one():
    spec = OperatorRegistry().resolve("pasteurize")
    assert spec is not None
    assert spec.required_arity == 1
    assert spec.max_arity == 1
    compile_alpha("pasteurize(close)")


def test_every_numeric_config_has_parse():
    from alpha_dsl.types import ValueType

    reg = OperatorRegistry()
    for name in sorted(reg.names()):
        op = reg.resolve(name)
        for arg in op.args:
            if (
                arg.value_type == ValueType.CONFIG
                and isinstance(arg.default, (int, float))
                and not isinstance(arg.default, bool)
            ):
                assert arg.parse is not None, f"{name}.{arg.name} has no parse"

