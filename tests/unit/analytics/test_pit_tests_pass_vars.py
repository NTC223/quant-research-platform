from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parents[3]

PIT_TEST_FILES = [
    REPO_ROOT / "tests/curated/test_pit_fixtures.py",
    REPO_ROOT / "tests/curated/test_pit_freeze.py",
    REPO_ROOT / "tests/integration/test_pit_restatement.py",
]


def test_pit_test_files_exist():
    for p in PIT_TEST_FILES:
        assert p.exists(), f"File not found: {p}"


def test_every_pit_test_file_references_universe_vars():
    for p in PIT_TEST_FILES:
        source = p.read_text(encoding="utf-8")
        assert "pipelines.modeling.universe_vars" in source, (
            f"{p.name} does not reference pipelines.modeling.universe_vars"
        )


def test_every_dbt_command_in_pit_tests_passes_vars():
    for p in PIT_TEST_FILES:
        source = p.read_text(encoding="utf-8")
        assert "--vars" in source, f"{p.name} does not pass --vars"
        if "def _run_dbt" in source:
            assert "--vars" in source[source.index("def _run_dbt") :], (
                f"{p.name}: _run_dbt does not include --vars"
            )
