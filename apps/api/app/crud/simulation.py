from datetime import date

import asyncpg

from app.db import run_result as rr_repo
from app.db import runs as runs_repo

_DB_TO_API_STATUS = {
    "queued": "pending",
    "running": "running",
    "success": "completed",
    "failed": "failed",
    "cancelled": "cancelled",
}
_API_TO_DB_STATUS = {v: k for k, v in _DB_TO_API_STATUS.items()}


def to_api_status(db_status: str) -> str:
    try:
        return _DB_TO_API_STATUS[db_status]
    except KeyError:
        raise ValueError(f"alpha_runs.status không nhận diện được: {db_status!r}") from None


def to_db_status(api_status: str) -> str:
    try:
        return _API_TO_DB_STATUS[api_status]
    except KeyError:
        raise ValueError(f"SimulationStatus không nhận diện được: {api_status!r}") from None


async def resolve_alpha_id(conn, alpha_id: int | None) -> int:
    if alpha_id is not None:
        return alpha_id
    raise ValueError("alpha_id must not be None")


async def get_simulation(db: asyncpg.Connection, simulation_id: int):
    return await runs_repo.get_run(db, simulation_id)


async def get_simulations(db: asyncpg.Connection, *, user_id=None, alpha_id=None,
                          status=None, skip=0, limit=100):
    db_status = to_db_status(status) if status else None
    return await runs_repo.list_runs(
        db, user_id=user_id, alpha_id=alpha_id, status=db_status, skip=skip, limit=limit
    )


async def count_simulations(db: asyncpg.Connection, *, user_id=None, alpha_id=None,
                            status=None) -> int:
    db_status = to_db_status(status) if status else None
    return await runs_repo.count_runs(db, user_id=user_id, alpha_id=alpha_id, status=db_status)


async def create_simulation(db: asyncpg.Connection, simulation_in, alpha_id: int):
    target_id = alpha_id or getattr(simulation_in, "alpha_id", None)
    return await runs_repo.create_run(
        db,
        alpha_id=target_id,
        trigger_type="manual",
    )


async def update_simulation(db: asyncpg.Connection, simulation_id: int, status: str,
                            error_msg: str | None = None):
    return await runs_repo.set_status(db, simulation_id, to_db_status(status), error_msg)


_TERMINAL_DB_STATUSES = {"success", "failed", "cancelled"}


async def cancel_simulation(db: asyncpg.Connection, simulation):
    if simulation.status in _TERMINAL_DB_STATUSES:
        raise ValueError(f"Cannot cancel simulation with status: {simulation.status}")
    return await runs_repo.set_status(db, simulation.id, "cancelled")


async def get_simulation_result(db: asyncpg.Connection, simulation_id: int):
    return await rr_repo.get_by_run(db, simulation_id)


def to_response_dict(run) -> dict:
    settings = getattr(run, "settings", None) or {}
    if isinstance(settings, str):
        import json
        try:
            settings = json.loads(settings)
        except Exception:
            settings = {}
    universe = getattr(run, "universe", None) or (settings.get("universe", "SP500") if isinstance(settings, dict) else "SP500")

    start_d = getattr(run, "backtest_start_date", None)
    if hasattr(start_d, "isoformat"):
        start_date_str = start_d.isoformat()
    elif isinstance(start_d, str):
        start_date_str = start_d
    else:
        start_date_str = "2019-01-01"

    end_d = getattr(run, "backtest_end_date", None)
    if hasattr(end_d, "isoformat"):
        end_date_str = end_d.isoformat()
    elif isinstance(end_d, str):
        end_date_str = end_d
    else:
        end_date_str = "2023-12-31"

    progress = getattr(run, "progress", None)
    if progress is None:
        progress = 100 if getattr(run, "status", None) == "success" else 0

    return {
        "id": run.id,
        "alpha_id": run.alpha_id,
        "user_id": getattr(run, "user_id", None),
        "universe": universe,
        "start_date": start_date_str,
        "end_date": end_date_str,
        "settings": settings,
        "status": to_api_status(run.status),
        "progress": progress,
        "error_message": run.error_msg,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "completed_at": run.ended_at,
    }


_RESULT_FIELD_RENAME = {"mdd": "max_drawdown", "hitrate": "win_rate"}


def to_result_response_dict(row, simulation=None, self_corr=None) -> dict:
    data = {_RESULT_FIELD_RENAME.get(k, k): v for k, v in row.values.items()}
    row_id = getattr(row, "id", None) or row.run_id
    res = {
        "id": row_id,
        "simulation_id": row.run_id,
        "created_at": row.created_at,
        "total_trades": 0,
        **data,
    }

    book_size = 20_000_000.0
    if simulation and getattr(simulation, "settings", None):
        st = simulation.settings
        if isinstance(st, dict):
            book_size = float(st.get("book_size") or 20_000_000.0)
    from app.db.run_result import compute_equity_curve
    eq = compute_equity_curve(row, book_size)
    if eq is not None:
        res["equity_curve"] = eq
    elif "equity_curve" not in res:
        res["equity_curve"] = None

    from app.services.submit_rules import is_gate_passes
    res["is_gate_pass"] = is_gate_passes(data.get("is_gate"))

    fitness = data.get("fitness")
    if fitness is not None and not res.get("fitness_rating"):
        fit_val = float(fitness)
        if fit_val >= 2.5:
            res["fitness_rating"] = "Spectacular"
        elif fit_val >= 2.0:
            res["fitness_rating"] = "Excellent"
        elif fit_val >= 1.5:
            res["fitness_rating"] = "Good"
        elif fit_val >= 1.0:
            res["fitness_rating"] = "Average"
        else:
            res["fitness_rating"] = "Needs Improvement"

    if self_corr is not None:
        res["self_correlation_max"] = self_corr.max_corr
        res["self_correlation_min"] = self_corr.min_corr
        res["self_correlation_against_alpha_id"] = self_corr.against_alpha_id
        res["self_correlation_correlated_alphas"] = self_corr.correlated_alphas
        res["self_correlation_passed"] = self_corr.passed
        res["self_correlation_checked_at"] = self_corr.checked_at
        res["self_correlation_request_id"] = str(self_corr.request_id) if self_corr.request_id else None
        res["self_correlation_error"] = self_corr.error

    return res
