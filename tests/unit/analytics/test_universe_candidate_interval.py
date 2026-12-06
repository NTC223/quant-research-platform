from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
MEMBERSHIP = (DBT / "macros" / "universe_membership_body.sql").read_text(encoding="utf-8")


def test_universe_membership_body_has_masked_between_adv_and_eligible() -> None:
    adv_pos = MEMBERSHIP.find("adv as (")
    masked_pos = MEMBERSHIP.find("masked as (")
    eligible_pos = MEMBERSHIP.find("eligible as (")

    assert adv_pos != -1, "Không tìm thấy CTE adv trong universe_membership_body.sql"
    assert masked_pos != -1, "Không tìm thấy CTE masked trong universe_membership_body.sql"
    assert eligible_pos != -1, "Không tìm thấy CTE eligible trong universe_membership_body.sql"
    assert adv_pos < masked_pos < eligible_pos, "masked phải đứng sau adv và trước eligible"


def test_no_file_under_dbt_contains_universe_candidate_legacy_columns() -> None:
    forbidden = ["is_universe_candidate", "candidate_since_run"]
    violations: list[str] = []

    for path in DBT.rglob("*"):
        if path.is_file() and not path.name.startswith(".") and "__pycache__" not in str(path):
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for word in forbidden:
                if word in content:
                    violations.append(f"{path.relative_to(DBT)}: chứa {word}")

    assert not violations, f"Tìm thấy cột cũ trong analytics/dbt:\n" + "\n".join(violations)


def test_universe_candidate_intervals_macro_exists() -> None:
    macro_file = DBT / "macros" / "universe_candidate_intervals.sql"
    assert macro_file.is_file(), "analytics/dbt/macros/universe_candidate_intervals.sql không tồn tại"
    text = macro_file.read_text(encoding="utf-8")
    assert "{% macro universe_candidate_intervals(" in text


def test_internal_universe_candidate_interval_model_exists() -> None:
    model_file = DBT / "models" / "curated" / "_internal" / "__universe_candidate_interval.sql"
    assert model_file.is_file(), "__universe_candidate_interval.sql không tồn tại"
    text = model_file.read_text(encoding="utf-8")
    assert re.search(r'universe_candidate_intervals\(source\([\'"]raw[\'"],\s*[\'"]raw_sharadar_tickers[\'"]\)\)', text)
