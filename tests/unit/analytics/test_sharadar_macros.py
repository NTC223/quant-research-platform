from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MACROS = ROOT / "analytics" / "dbt" / "macros"
TEXT = (MACROS / "sharadar.sql").read_text(encoding="utf-8")


def _body(name: str) -> str:
    text = (MACROS / "sharadar.sql").read_text(encoding="utf-8")
    start = text.index("{% macro " + name + "(")
    return text[start : text.index("{% endmacro %}", start)]


def test_no_legacy_macros_are_called_in_dbt() -> None:
    forbidden = ["sharadar_live_rows(", "sharadar_order_by(", "resolve_sharadar_ticker("]
    offenders = []
    for path in sorted((ROOT / "analytics" / "dbt").rglob("*")):
        if path.is_file() and path.suffix in {".sql", ".yml", ".yaml"}:
            for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith("--") or stripped.startswith("*") or stripped.startswith("{#"):
                    continue
                for f in forbidden:
                    if f in line:
                        offenders.append(f"{path.relative_to(ROOT)}:{line_no}: {f}")
    assert not offenders, "\n".join(offenders)


def test_universe_rule_keeps_rows_without_a_sic_code() -> None:
    body = _body("universe_category_and_sic")
    assert ".siccode is null or " in body
    assert "not in (" in body


def test_universe_rule_fails_the_compile_when_the_var_is_missing() -> None:
    body = _body("universe_rule")
    assert "var('universe', none)" in body
    assert "exceptions.raise_compiler_error" in body
    assert "pipelines.modeling.universe_vars" in body


def test_versions_expose_valid_from_run_as_run_date():
    body = _body("sharadar_versions")
    assert "valid_from_run as run_date" in body
    assert "load_mode as mode" in body


def test_current_is_open_version():
    assert "valid_to_run is null" in _body("sharadar_current")


def test_resolve_permaticker_does_not_look_up_tickers():
    text = (MACROS / "resolve_permaticker.sql").read_text(encoding="utf-8")
    body = text[text.index("{% macro resolve_permaticker("):]
    assert "scheme = 'sharadar_permaticker'" in body
    assert ".ticker =" not in body
    assert "firstpricedate" not in body
    assert "sharadar_latest" in body


def test_latest_macro_structure():
    body = _body("sharadar_latest")
    assert "with _sl_ranked as (" in body
    assert "row_number() over (" in body
    assert "order by _sl_raw.valid_from_run desc" in body
    assert "from _sl_ranked _sl" in body
    assert "where _sl._sl_rn = 1" in body
    assert "_sl.valid_from_run as run_date" in body
    assert "_sl.load_mode as mode" in body


def test_no_standardize_model_calls_sharadar_current_on_raw_sharadar_tickers() -> None:
    standardize_dir = ROOT / "analytics" / "dbt" / "models" / "standardize"
    offenders = []
    for path in sorted(standardize_dir.rglob("*.sql")):
        text = path.read_text(encoding="utf-8")
        if "sharadar_current" in text and "raw_sharadar_tickers" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"Các model sau vẫn gọi sharadar_current trên raw_sharadar_tickers:\n" + "\n".join(offenders)


def test_rewrite_floor_reads_load_log_and_window_var():
    text = (MACROS / "rewrite_floor.sql").read_text(encoding="utf-8")
    assert "raw_load_log" in text
    assert "var('settle_window_days')" in text
    assert "'correction'" not in text
    assert "trunc(" in text

