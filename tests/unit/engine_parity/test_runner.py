import ast
from datetime import date
import pathlib

from engine_parity.runner import calendar_window, compile_expression

ROOT = pathlib.Path(__file__).resolve().parents[3]


def test_calendar_window_returns_calendar_bounds():
    assert calendar_window(date(2019, 1, 2), date(2023, 12, 29)) == ["2019-01-01", "2023-12-31"]


def test_runner_calls_the_worker_body_and_does_not_reimplement_it():
    source = (ROOT / "packages" / "engine_parity" / "runner.py").read_text(encoding="utf-8")
    assert "_run_window(" in source
    for forbidden in ("build_weights", "compute_pnl", "apply_mask", "evaluate_artifact", "build_grid"):
        assert forbidden not in source, forbidden


def test_runner_module_imports_without_the_worker_on_the_path():
    tree = ast.parse((ROOT / "packages" / "engine_parity" / "runner.py").read_text(encoding="utf-8"))
    top_level = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = [getattr(n, "module", None) or n.names[0].name for n in top_level]
    assert not [n for n in names if n and (n == "app" or n.startswith("app.") or n.startswith("pyiceberg"))], names


def test_cli_never_imports_the_api_package():
    for path in [ROOT / "packages" / "engine_parity" / "runner.py", ROOT / "scripts" / "dev" / "engine_parity.py"]:
        text = path.read_text(encoding="utf-8")
        assert "apps/api" not in text and "compile_and_wrap" not in text, path.name
