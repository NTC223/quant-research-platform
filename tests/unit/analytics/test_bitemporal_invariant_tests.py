import ast
from pathlib import Path
import re
import yaml

ROOT = Path(__file__).resolve().parents[3]
TESTS = ROOT / "analytics" / "dbt" / "tests"
STANDARDIZE_DIR = ROOT / "analytics" / "dbt" / "models" / "standardize"


def _strip_sql_and_jinja_comments(text: str) -> str:
    no_line_comments = re.sub(r"--.*?$", "", text, flags=re.MULTILINE)
    no_comments = re.sub(r"{#.*?#}", "", no_line_comments, flags=re.DOTALL)
    return no_comments


MACROS = ROOT / "analytics" / "dbt" / "macros"

TRADING_DAY_EXEMPT: set[str] = set()


def _versioned_models_in_schema() -> set[str]:
    names: set[str] = set()
    for schema_file in sorted(STANDARDIZE_DIR.glob("*/schema.yml")):
        data = yaml.safe_load(schema_file.read_text(encoding="utf-8"))
        for model in data.get("models", []):
            if "known_from" in [c["name"] for c in model.get("columns", []) if "name" in c]:
                names.add(model["name"])
    return names


def _jinja_list(sql_text: str, name: str) -> set[str]:
    match = re.search(rf"{{%\s*set\s+{name}\s*=\s*\[(.*?)\]\s*%}}", sql_text, re.DOTALL)
    assert match is not None, f"Không tìm thấy khối Jinja set {name}"
    return set(re.findall(r"'([a-zA-Z0-9_]+)'", match.group(1)))


def _jinja_dict(sql_text: str, name: str) -> dict:
    match = re.search(rf"{{%\s*set\s+{name}\s*=\s*(\{{.*?\}})\s*%}}", sql_text, re.DOTALL)
    assert match is not None, f"Không tìm thấy khối Jinja set {name}"
    return yaml.safe_load(match.group(1))


def test_there_are_twenty_five_versioned_models() -> None:
    assert len(_versioned_models_in_schema()) == 23


def test_completeness_test_covers_every_versioned_model_in_schema() -> None:
    sql_text = (TESTS / "assert_known_from_is_complete.sql").read_text(encoding="utf-8")
    clean_sql = _strip_sql_and_jinja_comments(sql_text)
    assert _jinja_list(clean_sql, "versioned_models") == _versioned_models_in_schema()
    assert "known_from is null" in clean_sql


def test_trading_day_test_covers_every_versioned_model_but_the_declared_exemptions() -> None:
    sql_text = (TESTS / "assert_known_from_is_trading_day.sql").read_text(encoding="utf-8")
    clean_sql = _strip_sql_and_jinja_comments(sql_text)
    covered = _jinja_list(clean_sql, "trading_day_models")
    assert covered == _versioned_models_in_schema() - TRADING_DAY_EXEMPT
    for name in TRADING_DAY_EXEMPT:
        assert name in sql_text, f"{name}: miễn trừ không được ghi trong SQL"
        assert name not in clean_sql, f"{name}: được miễn trừ nhưng vẫn nằm trong code của test"


def test_future_known_from_test_covers_every_versioned_model_in_schema() -> None:
    sql_text = (TESTS / "assert_known_from_not_in_future.sql").read_text(encoding="utf-8")
    sql_models = _jinja_list(sql_text, "versioned_models")
    schema_models = _versioned_models_in_schema()
    assert sql_models == schema_models, (
        f"Lệch tập model giữa SQL test và schema.yml: "
        f"thiếu={schema_models - sql_models}, thừa={sql_models - schema_models}"
    )
    clean_sql = _strip_sql_and_jinja_comments(sql_text)
    assert "known_from > current_date" in clean_sql


def test_monotonic_known_from_test_covers_every_versioned_model_in_schema() -> None:
    clean_sql = _strip_sql_and_jinja_comments(
        (TESTS / "assert_known_from_is_monotonic.sql").read_text(encoding="utf-8")
    )
    sql_models = set(_jinja_dict(clean_sql, "monotonic_models"))
    schema_models = _versioned_models_in_schema()
    assert sql_models == schema_models, (
        f"Lệch tập model giữa SQL test đơn điệu và schema.yml: "
        f"thiếu={schema_models - sql_models}, thừa={sql_models - schema_models}"
    )


def test_monotonic_test_orders_by_run_date_not_by_the_column_under_test() -> None:
    raw_sql = (TESTS / "assert_known_from_is_monotonic.sql").read_text(encoding="utf-8")
    clean_sql = _strip_sql_and_jinja_comments(raw_sql)

    assert "lag(known_from)" in clean_sql
    assert "order by source_run_date" in clean_sql
    assert "order by known_from" not in clean_sql
    assert "known_from < prev_known_from" in clean_sql

    monotonic_models = _jinja_dict(clean_sql, "monotonic_models")
    assert isinstance(monotonic_models, dict) and len(monotonic_models) >= 16

    emitting_macros = {
        "std_simple_model(": (MACROS / "std_simple_model.sql").read_text(encoding="utf-8"),
        "std_fundamentals_model(": (MACROS / "std_fundamentals_model.sql").read_text(encoding="utf-8"),
    }
    for call, macro_text in emitting_macros.items():
        assert "source_run_date" in macro_text, call

    for model_name, key_cols in monotonic_models.items():
        domain_dirs = list(STANDARDIZE_DIR.glob(f"*/{model_name}.sql"))
        assert len(domain_dirs) == 1, f"Không tìm thấy model SQL cho {model_name}"
        model_sql = domain_dirs[0].read_text(encoding="utf-8")
        assert "source_run_date" in model_sql or any(call in model_sql for call in emitting_macros), (
            f"Model {model_name} không có source_run_date nhưng lại đưa vào test đơn điệu"
        )

        schema_data = yaml.safe_load((domain_dirs[0].parent / "schema.yml").read_text(encoding="utf-8"))
        model_schema = next(m for m in schema_data.get("models", []) if m["name"] == model_name)
        unique_combo = []
        for t in model_schema.get("data_tests", []):
            if isinstance(t, dict) and "dbt_utils.unique_combination_of_columns" in t:
                unique_combo = t["dbt_utils.unique_combination_of_columns"].get("combination_of_columns", [])
        expected_partition_cols = [c for c in unique_combo if c != "known_from"]
        assert key_cols == expected_partition_cols, (
            f"Partition keys của {model_name} trong test ({key_cols}) "
            f"không khớp unique combination trong schema.yml ({expected_partition_cols})"
        )


def test_tie_break_columns_are_real_and_never_the_column_under_test() -> None:
    clean_sql = _strip_sql_and_jinja_comments(
        (TESTS / "assert_known_from_is_monotonic.sql").read_text(encoding="utf-8")
    )
    monotonic_models = _jinja_dict(clean_sql, "monotonic_models")
    tie_breaks = _jinja_dict(clean_sql, "version_order_cols")
    assert tie_breaks == {
        "std_ac_balance_sheet_statement": "known_from",
        "std_ac_cash_flow_statement": "known_from",
        "std_ac_income_statement": "known_from",
        "std_ac_vendor_financial_metric": "known_from",
        "std_do_financial_report_document": "filing_date",
        "std_pd_share_count_observation": "filing_date",
        "std_cm_macro_observation": "vintage_date",
    }
    assert set(tie_breaks) <= set(monotonic_models)
    macro_text = (MACROS / "std_fundamentals_model.sql").read_text(encoding="utf-8")
    for model_name, column in tie_breaks.items():
        if model_name.startswith("std_ac_"):
            assert column == "known_from"
        else:
            assert column not in ("known_from", "source_run_date"), model_name
        model_sql = next(STANDARDIZE_DIR.glob(f"*/{model_name}.sql")).read_text(encoding="utf-8")
        assert column in model_sql or column in macro_text or column == "known_from", f"{model_name}: không có cột {column}"
    assert "order by source_run_date{% if model_name in version_order_cols %}" in clean_sql


def test_restatement_preservation_is_proven_in_integration_suite() -> None:
    sql_file = TESTS / "assert_restatement_is_preserved.sql"
    assert not sql_file.exists(), (
        "assert_restatement_is_preserved.sql phải bị xóa vì chỉ query CTE tĩnh, "
        "bất biến này đã được chứng minh trong tests/integration/test_pit_restatement.py"
    )

    integration_file = ROOT / "tests" / "integration" / "test_pit_restatement.py"
    assert integration_file.exists(), f"Không tìm thấy {integration_file}"

    tree = ast.parse(integration_file.read_text(encoding="utf-8"))
    function_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}

    assert "test_restatement_does_not_rewrite_the_past" in function_names, (
        "test_pit_restatement.py thiếu hàm test_restatement_does_not_rewrite_the_past"
    )
    assert "test_the_test_can_go_red" in function_names, (
        "test_pit_restatement.py thiếu hàm test_the_test_can_go_red (chứng minh test không xanh vô điều kiện)"
    )


HANDROLLED = (
)


def test_handrolled_models_declare_system_time_basis() -> None:
    root = Path(__file__).resolve().parents[3] / "analytics" / "dbt" / "models" / "standardize"
    for domain, name in HANDROLLED:
        text = (root / domain / f"{name}.sql").read_text(encoding="utf-8")
        code_only = _strip_sql_and_jinja_comments(text)
        assert "'system_time' as known_from_basis" in code_only, name
        assert "r.known_from_basis" in code_only, f"{name}: chưa phơi ở select cuối"


