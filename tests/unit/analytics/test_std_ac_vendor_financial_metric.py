from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
ACCOUNTING = ROOT / "analytics" / "dbt" / "models" / "standardize" / "accounting"
TEXT = (ACCOUNTING / "std_ac_vendor_financial_metric.sql").read_text(encoding="utf-8")
MODEL = next(
    m for m in yaml.safe_load((ACCOUNTING / "schema.yml").read_text(encoding="utf-8"))["models"]
    if m["name"] == "std_ac_vendor_financial_metric"
)

VENDOR_COLUMNS = [
    "assetsavg", "assetturnover", "bvps", "cashnequsd", "currentratio", "de", "debtusd", "divyield",
    "ebitdamargin", "ebitdausd", "ebitusd", "epsusd", "equityavg", "equityusd", "ev", "evebit",
    "evebitda", "fcf", "fcfps", "fxusd", "grossmargin", "invcap", "invcapavg", "marketcap",
    "netinccmnusd", "netmargin", "payoutratio", "pb", "pe", "pe1", "price", "ps", "ps1",
    "revenueusd", "roa", "roe", "roic", "ros", "sharefactor", "sps", "tangibles", "tbvps",
    "workingcapital",
]


def test_model_is_one_declarative_call() -> None:
    assert "std_fundamentals_model(" in TEXT
    assert "symbol" not in TEXT


def test_every_remaining_sf1_column_is_exposed_with_the_vendor_prefix() -> None:
    assert len(VENDOR_COLUMNS) == 43
    for name in VENDOR_COLUMNS:
        assert f"'vendor_{name}': '{name}'" in TEXT, name


def test_nothing_is_converted_to_raw_basis() -> None:
    assert "raw_basis" not in TEXT
    assert "to_raw_basis" not in TEXT


def test_description_says_vendor_basis_and_oracle() -> None:
    description = MODEL["description"]
    assert "nền của nhà cung cấp" in description
    assert "oracle" in description
    assert "bản quy đổi USD" in description


def test_schema_key() -> None:
    combos = [
        t["dbt_utils.unique_combination_of_columns"]["combination_of_columns"]
        for t in MODEL["data_tests"] if "dbt_utils.unique_combination_of_columns" in t
    ]
    assert ["reporting_security_id", "fiscal_year", "period", "known_from"] in combos
