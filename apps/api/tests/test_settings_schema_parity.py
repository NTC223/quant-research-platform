import ast
import pathlib

from app.schemas.alpha import SimulationSettings

_WORKER_SETTINGS = (
    pathlib.Path(__file__).resolve().parents[3]
    / "apps" / "worker" / "app" / "services" / "settings_validation.py"
)


def _resolved_settings_fields() -> set[str]:
    tree = ast.parse(_WORKER_SETTINGS.read_text(encoding="utf-8"))
    cls = next(
        n for n in ast.walk(tree)
        if isinstance(n, ast.ClassDef) and n.name == "ResolvedSettings"
    )
    return {
        n.target.id for n in cls.body
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)
    }


def test_worker_settings_file_ton_tai():
    assert _WORKER_SETTINGS.is_file(), f"Không thấy {_WORKER_SETTINGS}"


def test_ten_truong_khop_chinh_xac():
    assert set(SimulationSettings.model_fields) == _resolved_settings_fields()


def test_mac_dinh_khop_worker():
    s = SimulationSettings()
    assert s.delay == 1
    assert s.decay == 0
    assert s.truncation == 0.08
    assert s.neutralization == "market"
    assert s.pasteurize == "on"
    assert s.nan_handling == "off"
    assert s.book_size == 20_000_000.0
    assert s.test_period_years == 0
    assert s.universe == "TOP3000"


def _worker_simulation_settings_imports() -> set[str]:
    tree = ast.parse(_WORKER_SETTINGS.read_text(encoding="utf-8"))
    return {
        alias.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.module == "alpha_dsl.simulation_settings"
        for alias in n.names
    }


def _api_simulation_settings_imports() -> set[str]:
    api_schema_path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "app" / "schemas" / "alpha.py"
    )
    tree = ast.parse(api_schema_path.read_text(encoding="utf-8"))
    return {
        alias.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.module == "alpha_dsl.simulation_settings"
        for alias in n.names
    }


def test_worker_va_api_dung_cung_cac_hang():
    expected_constants = {
        "NEUTRALIZATION_VALUES",
        "PASTEURIZE_VALUES",
        "NAN_HANDLING_VALUES",
    }
    assert _worker_simulation_settings_imports() == expected_constants
    assert _api_simulation_settings_imports() == expected_constants

    from alpha_dsl.simulation_settings import (
        NAN_HANDLING_VALUES,
        NEUTRALIZATION_VALUES,
        PASTEURIZE_VALUES,
    )

    assert NEUTRALIZATION_VALUES == frozenset({"none", "market", "sector", "industry"})
    assert PASTEURIZE_VALUES == frozenset({"on", "off"})
    assert NAN_HANDLING_VALUES == frozenset({"on", "off"})

