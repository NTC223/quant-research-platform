import pytest

from alpha_dsl import DSL_VERSION, OPERATOR_REGISTRY_VERSION, SemanticError, compile_alpha, compile_alpha_pool


def test_compile_alpha_returns_json_serializable_artifact_shape():
    artifact = compile_alpha(
        """
        alpha = -group_rank(fnd2_ebitdm, industry) - group_rank(fnd2_ebitfr, industry);
        group_rank(fn_assets_fair_val_a, industry) > 0.5 ? alpha * 2 : alpha;
        """
    ).to_dict()

    assert artifact["dsl_version"] == DSL_VERSION
    assert artifact["operator_registry_version"] == OPERATOR_REGISTRY_VERSION
    assert len(artifact["source_hash"]) == 64
    assert artifact["ast"]["type"] == "Program"
    assert sorted(artifact["dependencies"]["fields"]) == [
        "fn_assets_fair_val_a",
        "fnd2_ebitdm",
        "fnd2_ebitfr",
        "industry",
    ]
    assert artifact["dependencies"]["lookback_days"] == 0
    assert artifact["diagnostics"] == []
    assert "alpha.alpha" in artifact["dag"]["outputs"]
    assert "alpha.final" in artifact["dag"]["outputs"]
    assert artifact["dag"]["nodes"]


def test_compile_alpha_pool_combines_ast_outputs_dependencies_and_deduped_dag():
    artifact = compile_alpha_pool(
        {
            "a": "x = ts_rank(close, 20); rank(x)",
            "b": "rank(ts_rank(close, 20))",
        }
    ).to_dict()

    assert sorted(artifact["ast"]) == ["a", "b"]
    assert artifact["dependencies"] == {"fields": ["close"], "lookback_days": 20}
    assert artifact["dag"]["outputs"]["a.final"] == artifact["dag"]["outputs"]["b.final"]
    assert len([node for node in artifact["dag"]["nodes"] if node["ref"] == "ts_rank"]) == 1
    assert len([node for node in artifact["dag"]["nodes"] if node["ref"] == "rank"]) == 1


def test_compile_alpha_surfaces_semantic_errors():
    with pytest.raises(SemanticError, match="overwrites a field name"):
        compile_alpha("close = volume; close")


import json

from alpha_dsl import DSL_VERSION, FieldSpec, InMemoryFieldCatalog, ValueType, check_units, compile_alpha, compile_alpha_pool

_UNIT_CATALOG = InMemoryFieldCatalog({
    "close": FieldSpec("close", ValueType.NUMERIC_MATRIX, dsl_unit="CSPrice:1"),
    "volume": FieldSpec("volume", ValueType.NUMERIC_MATRIX, dsl_unit="CSPrice:1,CSShare:1"),
})


def test_compile_alpha_puts_unit_warnings_in_artifact():
    art = compile_alpha("rank(close - volume)", field_catalog=_UNIT_CATALOG)
    [w] = art.diagnostics
    assert w["severity"] == "warning" and w["op"] == "subtract"
    assert json.loads(json.dumps(art.to_dict()))["diagnostics"] == [w]


def test_compile_alpha_clean_expression_has_no_diagnostics():
    assert compile_alpha("rank(close)", field_catalog=_UNIT_CATALOG).diagnostics == []


def test_pool_artifact_has_no_unit_warnings():
    art = compile_alpha_pool({"a1": "close - volume"}, field_catalog=_UNIT_CATALOG)
    assert art.diagnostics == []


def test_dsl_version_is_pinned():
    assert DSL_VERSION == "0.5.0"

