from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
STANDARDIZE_MODELS = DBT / "models" / "standardize"
MACROS = DBT / "macros"

STANDARDIZE_MACRO_FILES = [
    MACROS / "std_simple_model.sql",
    MACROS / "std_fundamentals_model.sql",
    MACROS / "sharadar_action_rows.sql",
    MACROS / "resolve_permaticker.sql",
]


def test_standardize_models_have_no_universe_candidate_or_universe_only() -> None:
    forbidden = ["is_universe_candidate", "universe_only", "candidate_since_run"]
    offenders = []
    for path in sorted(STANDARDIZE_MODELS.rglob("*.sql")):
        text = path.read_text(encoding="utf-8")
        for f in forbidden:
            if f in text:
                offenders.append(f"{path.relative_to(ROOT)}: chứa '{f}'")
    assert not offenders, "\n".join(offenders)


def test_standardize_schemas_have_no_universe_candidate() -> None:
    forbidden = ["is_universe_candidate", "candidate_since_run", "universe_only"]
    offenders = []
    for path in sorted(STANDARDIZE_MODELS.rglob("schema.yml")):
        text = path.read_text(encoding="utf-8")
        for f in forbidden:
            if f in text:
                offenders.append(f"{path.relative_to(ROOT)}: chứa '{f}'")
    assert not offenders, "\n".join(offenders)


def test_standardize_product_schema_has_no_universe_candidate() -> None:
    test_standardize_schemas_have_no_universe_candidate()


def test_all_standardize_files_have_no_universe_candidate_or_universe_only() -> None:
    forbidden = ["is_universe_candidate", "universe_only", "candidate_since_run"]
    offenders = []
    for path in sorted(STANDARDIZE_MODELS.rglob("*")):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            for f in forbidden:
                if f in text:
                    offenders.append(f"{path.relative_to(ROOT)}: chứa '{f}'")
    assert not offenders, "\n".join(offenders)


def test_standardize_unit_tests_have_no_universe_candidate() -> None:
    forbidden = ["is_universe_candidate", "candidate_since_run"]
    offenders = []
    for path in sorted(STANDARDIZE_MODELS.rglob("*unit_tests.yml")):
        text = path.read_text(encoding="utf-8")
        for f in forbidden:
            if f in text:
                offenders.append(f"{path.relative_to(ROOT)}: chứa '{f}'")
    assert not offenders, "\n".join(offenders)


def test_standardize_macros_have_no_universe_filter() -> None:
    forbidden = ["is_universe_candidate", "universe_only", "candidate_since_run"]
    offenders = []
    for path in STANDARDIZE_MACRO_FILES:
        text = path.read_text(encoding="utf-8")
        for f in forbidden:
            if f in text:
                offenders.append(f"{path.relative_to(ROOT)}: chứa '{f}'")
    assert not offenders, "\n".join(offenders)


def test_no_standardize_model_calls_universe_rule() -> None:
    offenders = []
    for path in sorted(STANDARDIZE_MODELS.rglob("*.sql")):
        text = path.read_text(encoding="utf-8")
        if "universe_rule(" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"Các model standardize sau vẫn gọi universe_rule:\n" + "\n".join(offenders)


def test_sharadar_sql_defines_universe_category_and_sic_and_universe_rule_calls_it() -> None:
    text = (MACROS / "sharadar.sql").read_text(encoding="utf-8")
    assert "{% macro universe_category_and_sic(" in text
    start = text.index("{% macro universe_rule(")
    rule_body = text[start : text.index("{% endmacro %}", start)]
    assert "universe_category_and_sic" in rule_body
