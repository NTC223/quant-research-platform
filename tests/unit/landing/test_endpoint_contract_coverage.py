from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def endpoint_index() -> dict[tuple[str, str], dict]:
    config = yaml.safe_load((ROOT / "configs/sources/data_sources.yaml").read_text(encoding="utf-8"))
    return {
        (source_name, endpoint_name): endpoint_config
        for source_name, source in config["sources"].items()
        for endpoint_name, endpoint_config in (source.get("endpoints") or {}).items()
    }


def contract_index() -> dict[tuple[str, str], list[str]]:
    index: dict[tuple[str, str], list[str]] = {}
    for path in sorted((ROOT / "contracts/raw").glob("*/*.schema.yaml")):
        contract = yaml.safe_load(path.read_text(encoding="utf-8"))
        index.setdefault((contract.get("source"), contract.get("source_endpoint")), []).append(path.name)
    return index


def test_every_enabled_endpoint_has_a_raw_contract() -> None:
    contracts = contract_index()
    missing = sorted(
        key for key, endpoint_config in endpoint_index().items()
        if endpoint_config.get("enabled") and key not in contracts
    )

    assert missing == [], f"enabled endpoint(s) with no raw contract: {missing}"


def test_every_raw_contract_points_at_a_real_endpoint() -> None:
    endpoints = endpoint_index()
    orphans = sorted(
        (key, names) for key, names in contract_index().items() if key not in endpoints
    )

    assert orphans == [], f"contract(s) referencing an unknown endpoint: {orphans}"


def test_no_two_contracts_claim_the_same_endpoint() -> None:
    duplicated = {key: names for key, names in contract_index().items() if len(names) > 1}

    assert duplicated == {}, f"endpoint(s) claimed by multiple contracts: {duplicated}"


def test_every_raw_contract_has_a_table_config() -> None:
    configured = {
        yaml.safe_load(p.read_text(encoding="utf-8"))["contract"]
        for p in (ROOT / "configs/tables").glob("**/*.yaml")
    }
    missing = sorted(
        str(p.relative_to(ROOT)).replace("\\", "/")
        for p in (ROOT / "contracts/raw").glob("*/*.schema.yaml")
        if str(p.relative_to(ROOT)).replace("\\", "/") not in configured
    )

    assert missing == [], f"contract(s) with no table config: {missing}"
