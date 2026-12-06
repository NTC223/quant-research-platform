from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODELS = ROOT / "analytics" / "dbt" / "models" / "standardize"

PAIRS = [
    ("group/std_gr_sector.sql", "sector"),
    ("group/std_gr_industry.sql", "industry"),
    ("product/std_pd_market_index.sql", "entity_name"),
]

CHILDREN = [
    ("involved_party/std_ip_legal_entity_version.sql", "sector"),
    ("involved_party/std_ip_legal_entity_version.sql", "industry"),
]


def test_parents_expose_a_normalized_key() -> None:
    for path, column in PAIRS:
        text = (MODELS / path).read_text(encoding="utf-8")
        assert f"upper(trim({column})) as {column}_key" in text, f"{path} thiếu khoá chuẩn hoá"


def test_parents_dedupe_on_the_normalized_key() -> None:
    for path, column in PAIRS:
        text = (MODELS / path).read_text(encoding="utf-8")
        assert f"partition by {column}_key" in text, f"{path} thiếu dedup theo khoá chuẩn hoá"
        assert "where rn = 1" in text


def test_children_apply_the_same_normalization() -> None:
    for path, column in CHILDREN:
        text = (MODELS / path).read_text(encoding="utf-8")
        assert f"upper(trim({column})) as {column}_key" in text, f"{path} thiếu chuẩn hoá phía child"
