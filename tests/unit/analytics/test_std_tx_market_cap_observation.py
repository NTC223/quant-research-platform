from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
TRANSACTION = ROOT / "analytics" / "dbt" / "models" / "standardize" / "transaction"
ACCOUNTING = ROOT / "analytics" / "dbt" / "models" / "standardize" / "accounting"


def test_std_tx_market_cap_observation_file_removed() -> None:
    assert not (TRANSACTION / "std_tx_market_cap_observation.sql").exists()


def test_std_tx_market_cap_observation_removed_from_schema() -> None:
    tx_models = yaml.safe_load((TRANSACTION / "schema.yml").read_text(encoding="utf-8"))["models"]
    assert not any(m["name"] == "std_tx_market_cap_observation" for m in tx_models)


def test_market_cap_now_in_std_ac_valuation_metric() -> None:
    ac_sql = (ACCOUNTING / "std_ac_valuation_metric.sql").read_text(encoding="utf-8")
    assert "'market_cap': 'cast(marketcap * 1000000 as decimal(28,4))'" in ac_sql

