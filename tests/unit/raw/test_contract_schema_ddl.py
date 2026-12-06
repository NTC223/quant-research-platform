from pipelines.raw.contract import contract_schema_ddl


def _contract(columns, metadata=None):
    return {"columns": columns, "metadata_columns": metadata or []}


def test_ddl_covers_payload_and_metadata_columns_in_order():
    ddl = contract_schema_ddl(
        _contract(
            [{"name": "symbol", "type": "string", "nullable": False}],
            [{"name": "run_date", "type": "date", "nullable": False}],
        )
    )
    assert ddl == "`symbol` string NOT NULL, `run_date` date NOT NULL"


def test_nullable_columns_carry_no_not_null_clause():
    ddl = contract_schema_ddl(_contract([{"name": "dividend", "type": "decimal(28,4)", "nullable": True}]))
    assert ddl == "`dividend` decimal(28,4)"


def test_missing_nullable_key_defaults_to_nullable():
    assert contract_schema_ddl(_contract([{"name": "x", "type": "string"}])) == "`x` string"


def test_column_names_are_quoted_so_reserved_words_survive():
    ddl = contract_schema_ddl(_contract([{"name": "range", "type": "string", "nullable": True}]))
    assert ddl == "`range` string"


def test_empty_contract_raises_rather_than_building_a_table_with_no_columns():
    import pytest

    with pytest.raises(ValueError, match="không có cột nào"):
        contract_schema_ddl(_contract([]))
