from datetime import date
from pathlib import Path
import re
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
L2_CASES_PATH = REPO_ROOT / "tests" / "fixtures" / "l2_cases.yaml"
MACRO_UNIT_TESTS_PATH = (
    REPO_ROOT
    / "analytics"
    / "dbt"
    / "models"
    / "standardize"
    / "common"
    / "_macro_unit_tests.yml"
)
MACRO_SQL_PATH = REPO_ROOT / "analytics" / "dbt" / "macros" / "l2_known_from.sql"


def test_l2_cases_in_sync():
    with open(L2_CASES_PATH, "r", encoding="utf-8") as f:
        l2_cases = yaml.safe_load(f)

    with open(MACRO_UNIT_TESTS_PATH, "r", encoding="utf-8") as f:
        macro_tests = yaml.safe_load(f)

    target_test = None
    for ut in macro_tests.get("unit_tests", []):
        if ut.get("name") == "l2_known_from_matches_shared_cases":
            target_test = ut
            break

    assert target_test is not None, "Unit test l2_known_from_matches_shared_cases not found in _macro_unit_tests.yml"

    expected_pairs = []
    for case in l2_cases:
        ts = case["published_at_utc"]
        exp = str(case["expected"])
        expected_pairs.append((ts, exp))

    actual_pairs = []
    for row in target_test.get("expect", {}).get("rows", []):
        ts = row["published_at"]
        kf = str(row["known_from"])
        actual_pairs.append((ts, kf))

    assert len(expected_pairs) > 0, "No cases found in l2_cases.yaml"
    assert len(actual_pairs) > 0, "No cases found in dbt unit test expect.rows"

    assert actual_pairs == expected_pairs, (
        f"L2 cases mismatch between l2_cases.yaml and _macro_unit_tests.yml:\n"
        f"In YAML but not dbt: {set(expected_pairs) - set(actual_pairs)}\n"
        f"In dbt but not YAML: {set(actual_pairs) - set(expected_pairs)}"
    )


def test_et_local_is_session_timezone_safe():
    with open(MACRO_SQL_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    content = re.sub(r"\{#.*?#\}", "", content, flags=re.DOTALL)
    content = re.sub(r"--.*$", "", content, flags=re.MULTILINE)

    match = re.search(r"\{%\s*macro\s+et_local\([^)]*\)\s*%\}(.*?)\{%\s*endmacro\s*%\}", content, flags=re.DOTALL)
    assert match is not None, "Macro et_local not found in l2_known_from.sql"

    body = match.group(1)
    assert "current_timezone()" in body, "et_local macro must call current_timezone() to be session timezone safe"
    assert "'America/New_York'" in body, "et_local macro must convert to 'America/New_York'"
