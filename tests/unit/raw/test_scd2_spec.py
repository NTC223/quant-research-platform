from pathlib import Path

import pytest
import yaml

from pipelines.raw.scd2.spec import ResolveSpec, load_scd2_spec

CONTRACTS = sorted(Path("contracts/raw").glob("*/*.schema.yaml"))


def _load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", CONTRACTS, ids=lambda p: p.stem)
def test_every_raw_contract_declares_scd2(path):
    assert load_scd2_spec(_load(path)) is not None


@pytest.mark.parametrize("path", CONTRACTS, ids=lambda p: p.stem)
def test_scd2_columns_exist_in_the_contract(path):
    contract = _load(path)
    spec = load_scd2_spec(contract)
    names = {c["name"] for c in contract["columns"]} | ({"permaticker"} if spec.resolve else set())
    assert set(spec.key) <= names
    assert set(spec.volatile_columns) <= names
    if spec.origin_column:
        assert spec.origin_column in names
    if spec.resolve:
        assert spec.resolve.date_column in names


def test_stocks_spec():
    spec = load_scd2_spec(_load(Path("contracts/raw/sharadar/raw_sharadar_stocks.schema.yaml")))
    assert spec.key == ("permaticker", "date")
    assert spec.resolve == ResolveSpec("SEP", "date", "price")
    assert "ticker" not in spec.hash_columns and "lastupdated" not in spec.hash_columns
    assert "raw_close" in spec.hash_columns


def test_actions_key_keeps_contraname_drops_name():
    spec = load_scd2_spec(_load(Path("contracts/raw/sharadar/raw_sharadar_actions.schema.yaml")))
    assert "contraname" in spec.key and "name" not in spec.key and "name" in spec.volatile_columns


def test_resolve_source_table_accepts_a_list_and_a_scalar() -> None:
    spec_scalar = ResolveSpec("SEP", "date", "price")
    assert spec_scalar.source_table == ("SEP",)

    spec_list = ResolveSpec(["SEP", "SFP"], "date", "price")
    assert spec_list.source_table == ("SEP", "SFP")


def test_table_configs_partition_by_origin_month():
    for path in Path("configs/tables/raw").glob("raw_*.yaml"):
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert config["write"]["mode"] == "scd2-merge", path
        expected = [] if path.stem == "raw_sharadar_tickers" else [{"transform": "month", "column": "origin_date"}]
        assert config["partition_strategy"]["spec"] == expected, path
