import ast
import pathlib

LANDING = pathlib.Path(__file__).resolve().parents[3] / "pipelines" / "landing"
REMOVED = {"universe_builder", "figi_jobs", "bandwidth_ledger", "row_cap", "date_windows"}


def test_removed_modules_are_gone() -> None:
    assert not {p.stem for p in LANDING.glob("*.py")} & REMOVED


def test_no_landing_module_imports_a_removed_module() -> None:
    for path in LANDING.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[-1]] + [alias.name for alias in node.names]
            elif isinstance(node, ast.Import):
                names = [alias.name.split(".")[-1] for alias in node.names]
            assert not set(names) & REMOVED, (path.name, names)


def test_run_batch_has_no_legacy_source_only_flags() -> None:
    source = (LANDING / "run_batch.py").read_text(encoding="utf-8")
    for flag in ("--universe-config", "--window-from", "--window-to"):
        assert flag not in source, flag
