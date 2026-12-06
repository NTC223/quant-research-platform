import pytest

from pipelines.raw.validation import contract_format, validate_contract


def base_contract(payload: dict) -> dict:
    return {
        "dataset": "raw_sharadar_stocks",
        "layer": "raw",
        "source": "sharadar",
        "source_endpoint": "stocks",
        "target_table": "lakehouse.raw.raw_sharadar_stocks",
        "payload": payload,
        "columns": [{"name": "ticker", "source": "ticker", "type": "string", "nullable": False}],
        "metadata_columns": [{"name": "run_date", "type": "date", "nullable": False}],
    }


def test_csv_contract_needs_no_root_or_explode() -> None:
    contract = base_contract({"format": "csv"})

    validate_contract(contract)
    assert contract_format(contract) == "csv"


def test_json_contract_still_needs_root_and_explode() -> None:
    with pytest.raises(ValueError, match="payload must define root and explode"):
        validate_contract(base_contract({"root": "payload"}))


def test_format_defaults_to_json_envelope() -> None:
    assert contract_format(base_contract({"root": "payload", "explode": True})) == "json_envelope"


def test_unknown_format_is_rejected() -> None:
    with pytest.raises(ValueError, match="unsupported payload.format 'parquet'"):
        validate_contract(base_contract({"format": "parquet"}))
