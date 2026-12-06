import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT_PATH = ROOT / "scripts" / "dev" / "metadata" / "standardize_dbml.py"

spec = importlib.util.spec_from_file_location("standardize_dbml", SCRIPT_PATH)
standardize_dbml = importlib.util.module_from_spec(spec)
sys.modules["standardize_dbml"] = standardize_dbml
spec.loader.exec_module(standardize_dbml)

DESCRIBE = """0: jdbc:hive2://localhost:10000> col_name\tdata_type\tcomment
security_id\tstring\tNULL
trade_date\tdate\tNULL
close\tdecimal(28,4)\tNULL
known_from\tdate\tNULL

# Partition Information\t\t
# col_name\tdata_type\tcomment
trade_date\tdate\tNULL
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _models_dir(tmp_path: Path) -> Path:
    root = tmp_path / "standardize"
    _write(root / "product" / "schema.yml", """
version: 2
models:
  - name: std_pd_security
    columns:
      - name: security_id
        data_tests: [not_null, unique]
      - name: symbol
        data_tests: [not_null, unique]
      - name: cik
""")
    _write(root / "transaction" / "schema.yml", """
version: 2
models:
  - name: std_tx_daily_price_bar
    data_tests:
      - dbt_utils.unique_combination_of_columns:
          combination_of_columns: [security_id, trade_date, known_from]
    columns:
      - name: security_id
        data_tests:
          - not_null
          - relationships:
              to: ref('std_pd_security')
              field: security_id
      - name: trade_date
""")
    return root


def test_parse_describe_stops_at_the_partition_section() -> None:
    assert standardize_dbml.parse_describe(DESCRIBE) == [
        ("security_id", "varchar"),
        ("trade_date", "date"),
        ("close", "decimal(28,4)"),
        ("known_from", "date"),
    ]


def test_load_models_reads_keys_and_references(tmp_path: Path) -> None:
    models = {m.name: m for m in standardize_dbml.load_models(_models_dir(tmp_path))}

    security = models["std_pd_security"]
    assert security.area == "product"
    assert security.primary_key == ("security_id",)
    assert security.unique_columns == ("symbol",)
    assert security.references == ()

    bar = models["std_tx_daily_price_bar"]
    assert bar.primary_key == ("security_id", "trade_date", "known_from")
    assert bar.references == (("security_id", "std_pd_security", "security_id"),)


def test_render_marks_keys_and_draws_references(tmp_path: Path) -> None:
    models = standardize_dbml.load_models(_models_dir(tmp_path))
    columns = {
        "std_pd_security": [("security_id", "varchar"), ("symbol", "varchar"), ("cik", "varchar")],
        "std_tx_daily_price_bar": standardize_dbml.parse_describe(DESCRIBE),
    }

    text = standardize_dbml.render(models, columns, generated_on="2026-10-08")

    assert "// ERD — analytics/dbt/models/standardize/ (2 models / 2 areas)" in text
    assert "Regenerated 2026-10-08" in text
    assert "Table product.std_pd_security {\n  security_id varchar [pk]\n  symbol varchar [unique]\n  cik varchar\n}" in text
    assert "  indexes {\n    (security_id, trade_date, known_from) [pk]\n  }" in text
    assert "Ref: transaction.std_tx_daily_price_bar.security_id > product.std_pd_security.security_id" in text
    assert text.index("Table product.std_pd_security") < text.index("Table transaction.std_tx_daily_price_bar")
    assert text.endswith("\n")


def test_render_refuses_a_model_without_physical_columns(tmp_path: Path) -> None:
    models = standardize_dbml.load_models(_models_dir(tmp_path))
    try:
        standardize_dbml.render(models, {"std_pd_security": [("security_id", "varchar")]}, generated_on="2026-10-08")
    except ValueError as error:
        assert "std_tx_daily_price_bar" in str(error)
    else:
        raise AssertionError("render phải từ chối khi thiếu cột vật lý của một model")


def test_render_refuses_a_key_column_missing_from_the_table(tmp_path: Path) -> None:
    models = standardize_dbml.load_models(_models_dir(tmp_path))
    columns = {
        "std_pd_security": [("security_id", "varchar"), ("symbol", "varchar")],
        "std_tx_daily_price_bar": [("security_id", "varchar"), ("trade_date", "date")],
    }
    try:
        standardize_dbml.render(models, columns, generated_on="2026-10-08")
    except ValueError as error:
        assert "known_from" in str(error)
    else:
        raise AssertionError("render phải từ chối khi khoá của schema.yml không có trong bảng")
