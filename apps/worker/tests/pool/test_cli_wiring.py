import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def test_pool_rank_console_script_declared() -> None:
    text = (ROOT / "apps" / "worker" / "pyproject.toml").read_text(encoding="utf-8")
    assert 'pool-rank = "app.pool.rank_cli:main"' in text


def test_pool_rank_takes_logical_date_only() -> None:
    text = (ROOT / "apps" / "worker" / "app" / "pool" / "rank_cli.py").read_text(encoding="utf-8")
    assert "--logical-date" in text
    assert "--data-build-id" not in text


def test_mega_cli_scripts_declared() -> None:
    p = Path("apps/worker/pyproject.toml") if Path("apps/worker/pyproject.toml").exists() else (ROOT / "apps" / "worker" / "pyproject.toml")
    raw = tomllib.loads(p.read_text(encoding="utf-8"))
    scripts = raw["project"]["scripts"]
    assert scripts["pool-mega-pnl"] == "app.pool.mega_cli:main_pnl"
    assert scripts["pool-stop"] == "app.pool.mega_cli:main_stop"
    assert scripts["pool-mega"] == "app.pool.mega_cli:main_mega"
    assert scripts["pool-night"] == "app.pool.night_cli:main"


def test_mega_cli_entrypoints_callable() -> None:
    from app.pool.mega_cli import main, main_mega, main_pnl, main_stop
    import pytest

    assert callable(main_pnl)
    assert callable(main_stop)
    assert callable(main_mega)
    assert callable(main)

    for fn in [main_pnl, main_stop, main_mega]:
        with pytest.raises(SystemExit) as exc:
            fn(["--help"])
        assert exc.value.code == 0

    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0


def test_mega_cli_module_phase_wiring() -> None:
    src = (ROOT / "apps" / "worker" / "app" / "pool" / "mega_cli.py").read_text(encoding="utf-8")
    assert '--phase' in src
    assert '"pnl"' in src and '"stop"' in src and '"mega"' in src
    assert 'if __name__ == "__main__":' in src


def test_challenge_daily_points_cli_takes_et_date() -> None:
    src = (ROOT / "apps" / "worker" / "app" / "challenge" / "daily_points.py").read_text(encoding="utf-8")
    assert "--et-date" in src
    assert "def main()" in src
    assert 'if __name__ == "__main__":' in src


def test_pool_night_cli_wiring() -> None:
    import pytest
    from app.pool.night_cli import main

    assert callable(main)
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0

    src = (ROOT / "apps" / "worker" / "app" / "pool" / "night_cli.py").read_text(encoding="utf-8")
    assert '"plan"' in src
    assert '"batch"' in src
    assert '"gather"' in src
    assert 'if __name__ == "__main__":' in src


