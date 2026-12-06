import csv
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
TEXT = (DBT / "models" / "standardize" / "transaction" / "std_tx_insider_transaction_type.sql").read_text(encoding="utf-8")
SEED = DBT / "seeds" / "seed_sec_transaction_code.csv"
MODEL = next(
    m for m in yaml.safe_load(
        (DBT / "models" / "standardize" / "transaction" / "schema.yml").read_text(encoding="utf-8")
    )["models"]
    if m["name"] == "std_tx_insider_transaction_type"
)

OBSERVED_CODES = set("A M S F P D J C G X L U I W E Z H O".split())


def test_model_reads_the_seed() -> None:
    assert "ref('seed_sec_transaction_code')" in TEXT


def test_seed_covers_every_code_seen_in_the_source() -> None:
    with SEED.open(encoding="utf-8", newline="") as fh:
        codes = {row["transaction_code"] for row in csv.DictReader(fh)}
    assert OBSERVED_CODES <= codes, sorted(OBSERVED_CODES - codes)
    assert len(codes) == 20


def test_schema_key() -> None:
    key = next(c for c in MODEL["columns"] if c["name"] == "transaction_code")
    assert set(key["data_tests"]) == {"not_null", "unique"}
