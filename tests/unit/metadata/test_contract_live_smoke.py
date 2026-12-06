from scripts.dev.metadata.contract_live_smoke import compare_contract_to_payload


def test_field_in_contract_but_not_in_response_is_reported() -> None:
    result = compare_contract_to_payload(
        contract_sources={"symbol", "eps", "revenue"},
        payload_keys={"symbol", "epsActual", "revenueActual"},
    )

    assert result.missing_from_response == {"eps", "revenue"}


def test_field_in_response_but_not_in_contract_is_reported_separately() -> None:
    result = compare_contract_to_payload(
        contract_sources={"adjClose"},
        payload_keys={"adjClose", "adjOpen", "adjHigh"},
    )

    assert result.unmapped_in_response == {"adjOpen", "adjHigh"}
    assert result.missing_from_response == set()


def test_partition_key_and_literal_sources_are_ignored() -> None:
    result = compare_contract_to_payload(
        contract_sources={"@partition_key", "date"}, payload_keys={"date"}
    )

    assert result.missing_from_response == set()
