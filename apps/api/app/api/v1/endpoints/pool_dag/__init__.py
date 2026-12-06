import datetime as dt

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.v1.endpoints.pool_dag.deps import require_portal_user
from app.db import pool_dag as repo
from app.db.pool import get_conn
from app.schemas.pool_dag import AlphaPage, Graph, NightItem, NightSummary, NodeDetail
from app.services import pool_dag_service as service

router = APIRouter(dependencies=[Depends(require_portal_user)])


async def _night_or_404(db: asyncpg.Connection, session_d: dt.date):
    night = await repo.get_night(db, session_d)
    if night is None:
        raise HTTPException(status_code=404, detail="night not found")
    return night


async def _context(db: asyncpg.Connection, session_d: dt.date):
    night = await _night_or_404(db, session_d)
    night_dag = await service.load_night_dag(db, session_d, [int(a) for a in night["alpha_ids"]])
    return night, night_dag, await repo.node_states(db, session_d)


@router.get("/nights", response_model=list[NightItem])
async def list_nights(db: asyncpg.Connection = Depends(get_conn)) -> list[dict]:
    return [dict(r) for r in await repo.list_nights(db)]


@router.get("/nights/{session_d}", response_model=NightSummary)
async def night_summary(session_d: dt.date, db: asyncpg.Connection = Depends(get_conn)) -> dict:
    night, night_dag, states = await _context(db, session_d)
    return service.build_summary(night, night_dag, states, await repo.batches(db, session_d))


@router.get("/nights/{session_d}/alphas", response_model=AlphaPage)
async def night_alphas(
    session_d: dt.date,
    q: str | None = None,
    status: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
    db: asyncpg.Connection = Depends(get_conn),
) -> dict:
    _, night_dag, states = await _context(db, session_d)
    return service.list_alphas(night_dag, states, q=q, status=status, offset=offset, limit=limit)


def _parse_alpha_ids(raw: str) -> list[int]:
    try:
        ids = [int(part) for part in raw.split(",") if part.strip()]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="alpha_ids must be integers") from exc
    if not 1 <= len(ids) <= service.MAX_GRAPH_ALPHAS:
        raise HTTPException(status_code=422, detail=f"alpha_ids must have 1-{service.MAX_GRAPH_ALPHAS} alphas")
    return ids


@router.get("/nights/{session_d}/graph", response_model=Graph)
async def night_graph(session_d: dt.date, alpha_ids: str, db: asyncpg.Connection = Depends(get_conn)) -> dict:
    ids = _parse_alpha_ids(alpha_ids)
    _, night_dag, states = await _context(db, session_d)
    outside = [a for a in ids if a not in night_dag.alpha_ids]
    if outside:
        raise HTTPException(status_code=422, detail=f"alpha {outside} not in this night")
    return service.build_graph(night_dag, states, ids)


@router.get("/nights/{session_d}/full-graph", response_model=Graph)
async def night_full_graph(session_d: dt.date, db: asyncpg.Connection = Depends(get_conn)) -> dict:
    _, night_dag, states = await _context(db, session_d)
    if len(night_dag.visible) > service.MAX_FULL_GRAPH_NODES:
        raise HTTPException(status_code=409, detail=f"merged DAG exceeds {service.MAX_FULL_GRAPH_NODES} nodes; the full graph is not drawn")
    return service.build_graph(night_dag, states, list(night_dag.alpha_ids))


@router.get("/nights/{session_d}/nodes/{node_id}", response_model=NodeDetail)
async def night_node(
    session_d: dt.date,
    node_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: asyncpg.Connection = Depends(get_conn),
) -> dict:
    _, night_dag, states = await _context(db, session_d)
    detail = service.build_node_detail(
        night_dag, states, await repo.batches(db, session_d), node_id, offset=offset, limit=limit
    )
    if detail is None:
        raise HTTPException(status_code=404, detail="node is not in this night's DAG")
    return detail
