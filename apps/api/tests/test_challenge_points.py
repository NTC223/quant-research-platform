from __future__ import annotations

from pathlib import Path
import pytest

from app.services.challenge_points import (
    PointsConfig,
    level_for,
    next_level_for,
    load_points_config,
)


@pytest.fixture
def cfg() -> PointsConfig:
    return load_points_config()


def test_config_loaded_correctly(cfg: PointsConfig) -> None:
    assert cfg.formula_version == "p3-v2"
    assert cfg.daily_cap == 2000
    assert cfg.universe_ref_size == 3000
    assert cfg.levels == {
        "bronze": 1000,
        "silver": 5000,
        "gold": 10000,
    }


def test_level_boundaries_pure(cfg: PointsConfig) -> None:
    levels = cfg.levels
    assert level_for(1000, levels) == "none"
    assert level_for(1001, levels) == "bronze"
    assert level_for(5000, levels) == "bronze"
    assert level_for(5001, levels) == "silver"
    assert level_for(10000, levels) == "silver"
    assert level_for(10001, levels) == "gold"


def test_config_file_is_labeled_project_design() -> None:
    path = Path(__file__).resolve().parents[3] / "configs" / "challenge" / "points.yaml"
    content = path.read_text(encoding="utf-8")
    assert "không phải công thức của WorldQuant" in content


def test_next_level_for_dung_quy_tac_so_nghiem_ngat():
    levels = {"bronze": 1000, "silver": 5000, "gold": 10000}
    assert next_level_for(0, levels) == ("bronze", 1000)
    assert next_level_for(1000, levels) == ("bronze", 1000)
    assert next_level_for(1001, levels) == ("silver", 5000)
    assert next_level_for(10000, levels) == ("gold", 10000)
    assert next_level_for(10001, levels) is None
