from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
MODELS = ROOT / "analytics" / "dbt" / "models" / "standardize"

TAUTOLOGICAL = [
    ("group", "std_gr_sector"),
    ("group", "std_gr_industry"),
]


def test_tautological_dimensions_say_so() -> None:
    for area, model_name in TAUTOLOGICAL:
        doc = yaml.safe_load((MODELS / area / "schema.yml").read_text(encoding="utf-8"))
        model = next(m for m in doc["models"] if m["name"] == model_name)
        assert "tautological" in model["description"].lower()
