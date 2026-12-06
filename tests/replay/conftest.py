from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Generator
import pytest

from tests.replay.run_replay import (
    DEFAULT_LANDING_DIR,
    run_replay,
    run_stepwise,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "replay: Đánh dấu test phát lại fixture R0–R5 trên cụm thật (bỏ qua mặc định, chạy bằng -m replay)",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if "replay" in (config.getoption("-m") or ""):
        return
    skip = pytest.mark.skip(reason="test phát lại fixture: chạy bằng -m replay")
    for item in items:
        if item.get_closest_marker("replay") is not None:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def replay_catalog() -> Any:
    from pyiceberg.catalog import load_catalog
    return load_catalog("default")


@pytest.fixture(scope="session")
def replay_execution(
    request: pytest.FixtureRequest,
    replay_catalog: Any,
) -> Generator[dict[str, Any], None, None]:
    landing_dir_env = os.environ.get("REPLAY_LANDING_DIR")
    landing_dir = Path(landing_dir_env) if landing_dir_env else DEFAULT_LANDING_DIR

    stepwise_runs_file = landing_dir / "runs.json"
    replay_runs_file = landing_dir / "runs_replay.json"

    reuse_existing = os.environ.get("REPLAY_REUSE_EXISTING", "").lower() in ("1", "true", "yes")

    try:
        if reuse_existing and stepwise_runs_file.exists() and replay_runs_file.exists():
            stepwise_res = json.loads(stepwise_runs_file.read_text(encoding="utf-8"))
            replay_res = json.loads(replay_runs_file.read_text(encoding="utf-8"))
        else:
            stepwise_res = run_stepwise(
                landing_dir=landing_dir,
                ns_prefix="fx",
                catalog=replay_catalog,
            )

            replay_res = run_replay(
                landing_dir=landing_dir,
                ns_prefix="fx2",
                catalog=replay_catalog,
            )

        yield {
            "stepwise": stepwise_res,
            "replay": replay_res,
            "landing_dir": landing_dir,
            "catalog": replay_catalog,
        }
    finally:
        if os.environ.get("REPLAY_KEEP", "").strip() != "1":
            from tests.replay.run_replay import (
                default_command_runner,
                delete_fixture_landing_prefix,
                drop_fixture_namespace,
            )

            rm_fn = lambda c: default_command_runner(c, None)
            for prefix in ["fx", "fx2"]:
                for layer in ["raw", "std", "cur"]:
                    ns = f"{prefix}_{layer}"
                    try:
                        drop_fixture_namespace(replay_catalog, ns, rm_runner=rm_fn)
                    except Exception:
                        pass
                try:
                    delete_fixture_landing_prefix(f"fixture-landing/{prefix}")
                except Exception:
                    pass
                try:
                    delete_fixture_landing_prefix(f"fixture-landing/{prefix}_clashing")
                except Exception:
                    pass
