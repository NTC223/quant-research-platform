from __future__ import annotations

import ast
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio

from common.publication_calendar import ET_ZONE
from app.db.pool import SEARCH_PATH, create_pool
from app.pool.night import BatchResult, PhaseAResult
from app.pool.night_cli import configure_cli_logging, main, run_batch_cli, run_plan
from app.pool.batch_plan import BatchPlan
from app.pool.night_db import close_night, open_night, record_skipped_alphas, start_run, write_batch_plan
from app.pool.node_state import NodeState, attach_node_states
from app.pool.session import Night, get_calendar, night_for_build

TEST_DB = os.environ.get("OLTP_TEST_DB", "research_test_n9")
DSN = f"postgresql://alpha:alpha_password@localhost:5432/{TEST_DB}"
ROOT = Path(__file__).resolve().parents[4]


async def _ensure_members(conn, alpha_ids: list[int] = [1, 101, 102]) -> None:
    await conn.execute(
        "INSERT INTO users (id, username, email, keycloak_id) VALUES (98000, 'night_cli_u', 'n_cli@e.com', 'kc_n_cli') ON CONFLICT (id) DO NOTHING"
    )
    for aid in alpha_ids:
        await conn.execute(
            "INSERT INTO research.alpha (id, user_id, name, expression, settings) VALUES ($1, 98000, $2, $3, '{}') ON CONFLICT (id) DO NOTHING",
            aid,
            f"alpha_{aid}",
            f"close + {aid}",
        )
        await conn.execute(
            "INSERT INTO pool.member (alpha_id, admitted_on) VALUES ($1, CURRENT_DATE) ON CONFLICT (alpha_id) DO NOTHING",
            aid,
        )


@pytest_asyncio.fixture
async def conn():
    pool = await create_pool(DSN, SEARCH_PATH, min_size=1, max_size=2)
    async with pool.acquire() as c:
        await c.execute("DELETE FROM pool.night_node")
        await c.execute("DELETE FROM pool.night_batch_alpha")
        await c.execute("DELETE FROM pool.night_batch_node")
        await c.execute("DELETE FROM pool.night_batch")
        await c.execute("DELETE FROM pool.night_alpha")
        await c.execute("DELETE FROM pool.night_run")
        await c.execute("DELETE FROM pool.night")
        await _ensure_members(c, [1, 101, 102])
        try:
            yield c
        finally:
            await c.execute("DELETE FROM pool.night_node")
            await c.execute("DELETE FROM pool.night_batch_alpha")
            await c.execute("DELETE FROM pool.night_batch_node")
            await c.execute("DELETE FROM pool.night_batch")
            await c.execute("DELETE FROM pool.night_alpha")
            await c.execute("DELETE FROM pool.night_run")
            await c.execute("DELETE FROM pool.night")
    await pool.close()


def _extract_parse_runner_json() -> Any:
    dag_path = ROOT / "infra" / "airflow" / "dags" / "pool_night_partial.py"
    src = dag_path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "parse_runner_json":
            node.decorator_list = []
            mod = ast.Module(body=[node], type_ignores=[])
            code = compile(mod, filename=str(dag_path), mode="exec")
            ns: dict[str, Any] = {"Any": Any, "json": json}
            exec(code, ns)
            return ns["parse_runner_json"]
    raise ValueError("Không tìm thấy hàm parse_runner_json")


def test_night_cli_plan_finalize_skipped_not_session(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["plan", "--mode", "finalize", "--today-et", "2026-10-25"])
    assert exc.value.code == 0

    out, err = capsys.readouterr()
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1, f"stdout phải có đúng 1 dòng JSON, thực tế có: {lines}"

    data = json.loads(lines[0])
    required_keys = {"skip", "session_d", "run_no", "batches", "build_id"}
    assert required_keys <= set(data.keys())
    assert data["skip"] is True
    assert data["batches"] == []

    assert "plan.finalize_skip_not_session" in err
    assert "plan.finalize_skip_not_session" not in out


@pytest.mark.asyncio
async def test_night_cli_plan_partial_skipped_not_open(conn, capsys) -> None:
    night = night_for_build(dt.datetime.now(ET_ZONE), get_calendar())
    session_d = night.session_d
    target = night.target
    await open_night(conn, session_d, target, alpha_ids=[101])
    await conn.execute("UPDATE pool.night SET state = 'finalizing' WHERE session_d = $1", session_d)

    with pytest.raises(SystemExit) as exc:
        main(["plan", "--mode", "partial"])
    assert exc.value.code == 0

    out, err = capsys.readouterr()
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1, f"stdout phải có đúng 1 dòng JSON, thực tế có {len(lines)}: {lines}"

    data = json.loads(lines[0])
    required_keys = {"skip", "session_d", "run_no", "batches", "build_id"}
    assert required_keys <= set(data.keys())
    assert data["skip"] is True
    assert data["batches"] == []
    assert "night state is" in data["reason"]

    assert "plan.partial_skipped_not_open" in err
    assert "plan.partial_skipped_not_open" not in out


@pytest.mark.asyncio
async def test_night_cli_plan_finalize_skipped_closed(conn, capsys) -> None:
    session_d = dt.date(2026, 10, 21)
    target = dt.date(2026, 10, 22)
    await open_night(conn, session_d, target, alpha_ids=[101])
    await close_night(conn, session_d, data_build_id="b_test_closed")

    with pytest.raises(SystemExit) as exc:
        main(["plan", "--mode", "finalize", "--today-et", "2026-10-22"])
    assert exc.value.code == 0

    out, err = capsys.readouterr()
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1, f"stdout phải có đúng 1 dòng JSON, thực tế: {lines}"

    data = json.loads(lines[0])
    required_keys = {"skip", "session_d", "run_no", "batches", "build_id"}
    assert required_keys <= set(data.keys())
    assert data["skip"] is True
    assert data["build_id"] == "b_test_closed"

    assert "plan.finalize_skipped_closed" in err
    assert "plan.finalize_skipped_closed" not in out


@pytest.mark.asyncio
async def test_night_cli_plan_finalize_held_no_build(conn, capsys) -> None:
    sess_d = dt.date(2026, 10, 22)
    targ_d = dt.date(2026, 10, 23)
    await open_night(conn, sess_d, targ_d, alpha_ids=[101])

    with patch("app.pool.night_cli.latest_build_before", return_value=None):
        with pytest.raises(SystemExit) as exc:
            main(["plan", "--mode", "finalize", "--today-et", "2026-10-23"])
        assert exc.value.code == 0

    out, err = capsys.readouterr()
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1, f"stdout phải có đúng 1 dòng JSON, thực tế: {lines}"

    data = json.loads(lines[0])
    required_keys = {"skip", "session_d", "run_no", "batches", "build_id"}
    assert required_keys <= set(data.keys())
    assert data["skip"] is True
    assert data["held"] is True
    assert "late" in data


@pytest.mark.asyncio
async def test_night_cli_gather_partial(conn, capsys) -> None:
    session_d = dt.date(2026, 10, 19)
    await open_night(conn, session_d, dt.date(2026, 10, 20), alpha_ids=[])

    with pytest.raises(SystemExit) as exc:
        main(["gather", "--mode", "partial", "--session-d", "2026-10-19", "--run-no", "1"])
    assert exc.value.code == 0

    out, err = capsys.readouterr()
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1

    data = json.loads(lines[0])
    assert data == {"status": "done", "session_d": "2026-10-19", "run_no": 1}
    assert "gather" not in out or "{" in out


@pytest.mark.asyncio
async def test_night_cli_gather_finalize_empty_pool(conn, capsys) -> None:
    session_d = dt.date(2026, 10, 19)
    await open_night(conn, session_d, dt.date(2026, 10, 20), alpha_ids=[])

    with pytest.raises(SystemExit) as exc:
        main(["gather", "--mode", "finalize", "--session-d", "2026-10-19", "--run-no", "1"])
    assert exc.value.code == 0

    out, err = capsys.readouterr()
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1

    data = json.loads(lines[0])
    gather_keys = {"held", "late", "session_d", "build_id"}
    assert gather_keys <= set(data.keys())


@pytest.mark.asyncio
async def test_night_cli_gather_finalize_all_alphas_oversize(conn, capsys) -> None:
    session_d = dt.date(2026, 10, 19)
    await open_night(conn, session_d, dt.date(2026, 10, 20), alpha_ids=[101, 102])
    await record_skipped_alphas(conn, session_d, {101: 20.0, 102: 30.0})

    with pytest.raises(SystemExit) as exc:
        main(["gather", "--mode", "finalize", "--session-d", "2026-10-19", "--run-no", "1"])
    assert exc.value.code == 0

    out, _ = capsys.readouterr()
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1
    assert {"held", "late", "session_d", "build_id"} <= set(json.loads(lines[0]).keys())


@pytest.mark.asyncio
async def test_night_cli_gather_some_alphas_without_batches_still_errors(conn, capsys) -> None:
    session_d = dt.date(2026, 10, 19)
    await open_night(conn, session_d, dt.date(2026, 10, 20), alpha_ids=[101, 102])
    await record_skipped_alphas(conn, session_d, {101: 20.0})

    with pytest.raises(SystemExit) as exc:
        main(["gather", "--mode", "finalize", "--session-d", "2026-10-19", "--run-no", "1"])
    assert exc.value.code == 1


@pytest.mark.asyncio
async def test_night_cli_gather_error_incomplete_exits_1_no_stdout_json(conn, capsys) -> None:
    session_d = dt.date(2026, 10, 19)
    await open_night(conn, session_d, dt.date(2026, 10, 20), alpha_ids=[101])
    await start_run(conn, session_d, kind="finalize", build_id="b_test")
    from app.pool.batch_plan import BatchPlan
    b = BatchPlan(batch_no=0, alpha_ids=[101], node_ids=["close"], est_ram_gb=1.0)
    await write_batch_plan(conn, session_d, 1, [b], build_id="b_test")

    with pytest.raises(SystemExit) as exc:
        main(["gather", "--mode", "finalize", "--session-d", "2026-10-19", "--run-no", "1"])
    assert exc.value.code == 1

    out, err = capsys.readouterr()
    assert out.strip() == ""
    assert "gather.batches_incomplete" in err


@pytest.mark.asyncio
async def test_night_cli_batch_skip_and_done(conn, capsys) -> None:
    session_d = dt.date(2026, 10, 19)
    await open_night(conn, session_d, dt.date(2026, 10, 20), alpha_ids=[101])
    await close_night(conn, session_d)

    with pytest.raises(SystemExit) as exc:
        main(["batch", "--session-d", "2026-10-19", "--run-no", "1", "--batch-no", "0"])
    assert exc.value.code == 0

    out, err = capsys.readouterr()
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["status"] == "skipped"


def test_night_cli_subprocess_real_execution_separation() -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{ROOT}:{ROOT}/packages:{ROOT}/apps/worker"
    env["OLTP_TEST_DB"] = TEST_DB

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.pool.night_cli",
            "plan",
            "--mode",
            "finalize",
            "--today-et",
            "2026-10-25",
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1, f"stdout phải có đúng 1 dòng, thực tế: {proc.stdout}"

    parsed = json.loads(lines[0])
    assert parsed["skip"] is True
    assert "plan.finalize_skip_not_session" in proc.stderr
    assert "plan.finalize_skip_not_session" not in proc.stdout


def test_parse_runner_json_with_single_line_stdout() -> None:
    parse_fn = _extract_parse_runner_json()
    plan_required = ("skip", "session_d", "run_no", "batches", "build_id")
    gather_required = ("status", "session_d", "run_no")

    real_partial_skipped = (
        '{"skip": true, "session_d": "2026-10-19", "run_no": null, '
        '"batches": [], "build_id": null, "reason": "night state is closed"}\n'
    )
    res = parse_fn(real_partial_skipped, plan_required)
    assert res["skip"] is True
    assert res["session_d"] == "2026-10-19"
    assert res["run_no"] is None
    assert res["batches"] == []

    real_partial_active = (
        '{"skip": false, "session_d": "2026-10-20", "run_no": 1, '
        '"batches": [0, 1], "build_id": "b_xyz"}\n'
    )
    res2 = parse_fn(real_partial_active, plan_required)
    assert res2["skip"] is False
    assert res2["batches"] == [0, 1]

    real_gather = '{"status": "done", "session_d": "2026-10-19", "run_no": 1}\n'
    res3 = parse_fn(real_gather, gather_required)
    assert res3["status"] == "done"


_D = dt.date(2026, 10, 21)
_T = dt.date(2026, 10, 22)
_BUILD = SimpleNamespace(data_build_id="b1")


async def _clean_nodes(conn) -> None:
    await conn.execute("DELETE FROM pool.night_node")


async def _node_rows(conn) -> dict[str, Any]:
    rows = await conn.fetch("SELECT * FROM pool.night_node WHERE session_d = $1", _D)
    return {r["node_id"]: r for r in rows}


async def _batch_row(conn) -> Any:
    return await conn.fetchrow("SELECT state, error, drafts_written FROM pool.night_batch WHERE session_d = $1", _D)


async def _seed_batch(conn) -> None:
    await _clean_nodes(conn)
    await open_night(conn, _D, _T, alpha_ids=[1])
    await start_run(conn, _D, kind="partial", build_id="b1")
    await write_batch_plan(conn, _D, 1, [BatchPlan(batch_no=0, alpha_ids=[1], node_ids=["n1", "n2"], est_ram_gb=0.1)], build_id="b1")


async def _call_batch(conn, run_batch_fake) -> dict[str, Any]:
    async def no_alphas(_conn, _ids):
        return {}

    with patch("app.pool.night_cli.run_batch", run_batch_fake), \
            patch("app.pool.night_cli._load_live_alphas", no_alphas), \
            patch("app.pool.night_cli.build_by_id", lambda *_a, **_k: _BUILD):
        return await run_batch_cli(conn, None, session_d=_D, run_no=1, batch_no=0, loader=object(), cache=object())


@pytest.mark.asyncio
async def test_run_batch_cli_failure_writes_states_and_marks_failed(conn) -> None:
    await _seed_batch(conn)

    def fail(**_k):
        exc = ZeroDivisionError("chia 0")
        attach_node_states(exc, {
            "n1": NodeState("n1", "failed", 1, 0, error="ZeroDivisionError: chia 0"),
            "n2": NodeState("n2", "not_run", 1, 0),
        })
        raise exc

    with pytest.raises(ZeroDivisionError):
        await _call_batch(conn, fail)

    rows = await _node_rows(conn)
    assert rows["n1"]["state"] == "failed" and rows["n2"]["state"] == "not_run"
    batch = await _batch_row(conn)
    assert batch["state"] == "failed"
    assert batch["error"] == "ZeroDivisionError: chia 0"
    await _clean_nodes(conn)


@pytest.mark.asyncio
async def test_run_batch_cli_plain_exception_marks_failed(conn) -> None:
    await _seed_batch(conn)

    def fail(**_k):
        raise OSError("nạp hỏng")

    with pytest.raises(OSError):
        await _call_batch(conn, fail)

    batch = await _batch_row(conn)
    assert batch["state"] == "failed" and batch["error"] == "OSError: nạp hỏng"
    assert await _node_rows(conn) == {}


@pytest.mark.asyncio
async def test_run_batch_cli_success_writes_states(conn) -> None:
    await _seed_batch(conn)

    def ok(**_k):
        return BatchResult(computed={"n1"}, drafts={}, node_states={"n1": NodeState("n1", "computed", 1, 0)})

    res = await _call_batch(conn, ok)

    assert res["status"] == "done"
    assert (await _node_rows(conn))["n1"]["state"] == "computed"
    batch = await _batch_row(conn)
    assert batch["state"] == "done" and batch["error"] is None
    await _clean_nodes(conn)


@pytest.mark.asyncio
async def test_state_write_failure_does_not_fail_batch(conn) -> None:
    await _seed_batch(conn)

    def ok(**_k):
        return BatchResult(computed={"n1"}, drafts={}, node_states={"n1": NodeState("n1", "bogus", 1, 0)})

    with patch("app.pool.night_db.logger.warning") as warn:
        res = await _call_batch(conn, ok)

    assert res["status"] == "done"
    assert warn.called
    assert (await _batch_row(conn))["state"] == "done"


@pytest.mark.asyncio
async def test_run_batch_cli_retry_same_batch_overrides_to_computed(conn) -> None:
    await _seed_batch(conn)

    def fail(**_k):
        exc = ZeroDivisionError("chia 0")
        attach_node_states(exc, {
            "n1": NodeState("n1", "failed", 1, 0, error="ZeroDivisionError: chia 0"),
            "n2": NodeState("n2", "not_run", 1, 0),
        })
        raise exc

    with pytest.raises(ZeroDivisionError):
        await _call_batch(conn, fail)

    rows = await _node_rows(conn)
    assert rows["n1"]["state"] == "failed"
    assert rows["n2"]["state"] == "not_run"

    def ok(**_k):
        return BatchResult(
            computed={"n1", "n2"},
            drafts={},
            node_states={
                "n1": NodeState("n1", "computed", 1, 0),
                "n2": NodeState("n2", "computed", 1, 0),
            },
        )

    res = await _call_batch(conn, ok)
    assert res["status"] == "done"

    rows_after = await _node_rows(conn)
    assert rows_after["n1"]["state"] == "computed"
    assert rows_after["n2"]["state"] == "computed"

    batch = await _batch_row(conn)
    assert batch["state"] == "done"
    await _clean_nodes(conn)


@pytest.mark.asyncio
async def test_run_batch_cli_mark_batch_failure_raises_original_error(conn) -> None:
    await _seed_batch(conn)

    def fail(**_k):
        raise ZeroDivisionError("lỗi tính toán gốc")

    async def fail_mark(*_a, **_k):
        raise RuntimeError("mark_batch hỏng")

    with patch("app.pool.night_cli.mark_batch", fail_mark), \
            patch("app.pool.night_cli.logger.warning") as warn:
        with pytest.raises(ZeroDivisionError, match="lỗi tính toán gốc"):
            await _call_batch(conn, fail)

    warn.assert_called_once()
    assert warn.call_args[0][0] == "night_cli.mark_batch_failed"
    await _clean_nodes(conn)


async def _call_plan(conn, phase_a_fake, mode: str = "partial") -> dict[str, Any]:
    async def no_alphas(_conn, _ids):
        return {}

    with patch("app.pool.night_cli.phase_a", phase_a_fake), \
            patch("app.pool.night_cli._load_live_alphas", no_alphas), \
            patch("app.pool.night_cli.latest_build", lambda *_a, **_k: _BUILD), \
            patch("app.pool.night_cli.latest_build_before", lambda *_a, **_k: _BUILD), \
            patch("app.pool.night_cli.finalize_night", lambda *_a, **_k: Night(session_d=_D, target=_T)), \
            patch("app.pool.night_cli.night_for_build", lambda *_a, **_k: Night(session_d=_D, target=_T)):
        return await run_plan(conn, None, None, mode=mode, loader=object(), cache=object(), today_et=_T)


@pytest.mark.asyncio
async def test_run_plan_writes_phase_a_states(conn) -> None:
    await _clean_nodes(conn)

    def ok(**_k):
        return PhaseAResult(run_no=1, shared_nodes=[], batches=[], node_states={"f": NodeState("f", "waiting", 1)})

    await _call_plan(conn, ok)

    assert (await _node_rows(conn))["f"]["state"] == "waiting"
    await _clean_nodes(conn)


@pytest.mark.asyncio
async def test_run_plan_phase_a_failed_writes_then_raises(conn) -> None:
    await _clean_nodes(conn)

    def fail(**_k):
        exc = ZeroDivisionError("chia 0")
        attach_node_states(exc, {"s": NodeState("s", "failed", 1, error="ZeroDivisionError: chia 0")})
        raise exc

    with pytest.raises(ZeroDivisionError):
        await _call_plan(conn, fail)

    assert (await _node_rows(conn))["s"]["state"] == "failed"
    await _clean_nodes(conn)


@pytest.mark.asyncio
async def test_run_plan_phase_a_fail_then_finalize_bumps_run_no_and_computes(conn) -> None:
    await _clean_nodes(conn)
    await open_night(conn, _D, _T, alpha_ids=[1])

    def boom(*, night, run_no, **k):
        exc = OSError("nạp grid hỏng")
        attach_node_states(exc, {"n1": NodeState("n1", "not_run", run_no, error="OSError")})
        raise exc

    with pytest.raises(OSError):
        await _call_plan(conn, boom, mode="partial")

    rows = await _node_rows(conn)
    assert rows["n1"]["state"] == "not_run"

    def ok_finalize(*, night, run_no, **k):
        return PhaseAResult(
            run_no=run_no,
            shared_nodes=[],
            batches=[BatchPlan(batch_no=0, alpha_ids=[1], node_ids=["n1"], est_ram_gb=0.1)],
            node_states={"n1": NodeState("n1", "computed", run_no)},
        )

    f = await _call_plan(conn, ok_finalize, mode="finalize")
    assert f["run_no"] > 1
    assert (await _node_rows(conn))["n1"]["state"] == "computed"
    await _clean_nodes(conn)


@pytest.mark.asyncio
async def test_run_plan_partial_fail_then_partial_retry_bumps_run_no_and_computes(conn) -> None:
    await _clean_nodes(conn)
    await open_night(conn, _D, _T, alpha_ids=[1])

    def boom_fail(*, night, run_no, **k):
        exc = OSError("lỗi pha A")
        attach_node_states(exc, {"n1": NodeState("n1", "failed", run_no, error="OSError")})
        raise exc

    with pytest.raises(OSError):
        await _call_plan(conn, boom_fail, mode="partial")

    rows = await _node_rows(conn)
    assert rows["n1"]["state"] == "failed"
    fail_run_no = rows["n1"]["run_no"]

    def ok_partial(*, night, run_no, **k):
        return PhaseAResult(
            run_no=run_no,
            shared_nodes=[],
            batches=[BatchPlan(batch_no=0, alpha_ids=[1], node_ids=["n1"], est_ram_gb=0.1)],
            node_states={"n1": NodeState("n1", "computed", run_no)},
        )

    p2 = await _call_plan(conn, ok_partial, mode="partial")
    assert p2["run_no"] > fail_run_no
    assert (await _node_rows(conn))["n1"]["state"] == "computed"
    await _clean_nodes(conn)


def test_pinned_build_raises_instead_of_falling_back_to_latest() -> None:
    from app.pool.night_cli import _pinned_build
    from app.services.errors import PinnedBuildMissingError

    def missing(*_a, **_k):
        raise ValueError("Build 'b-old' not found")

    latest = MagicMock(return_value=_BUILD)
    with patch("app.pool.night_cli.build_by_id", missing), patch("app.pool.night_cli.latest_build", latest):
        with pytest.raises(PinnedBuildMissingError):
            _pinned_build(object(), "b-old")
    latest.assert_not_called()


def test_pinned_build_uses_the_pinned_row_or_latest_when_nothing_pinned() -> None:
    from app.pool.night_cli import _pinned_build

    pinned = SimpleNamespace(data_build_id="b-old")
    with patch("app.pool.night_cli.build_by_id", lambda _c, bid: pinned if bid == "b-old" else None), \
            patch("app.pool.night_cli.latest_build", lambda *_a, **_k: _BUILD):
        assert _pinned_build(object(), "b-old") is pinned
        assert _pinned_build(object(), "") is _BUILD
