from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

FilterOp = Literal["gt", "gte", "lt", "lte", "eq", "neq", "between", "contains", "startswith", "in"]


def _latest(col: str) -> str:
    return (
        "(SELECT rr." + col + " FROM research.run_result rr "
        "JOIN research.alpha_runs lr ON lr.id = rr.run_id "
        "WHERE lr.alpha_id = a.id ORDER BY lr.created_at DESC, lr.id DESC LIMIT 1)"
    )


@dataclass(frozen=True)
class FieldSpec:
    kind: Literal["number", "text", "date", "enum", "tag"]
    expr: str


FIELDS: dict[str, FieldSpec] = {
    "id": FieldSpec("text", "a.id::text"),
    "name": FieldSpec("text", "a.name"),
    "tag": FieldSpec("tag", ""),
    "status": FieldSpec("enum", "COALESCE(ast.state, 'draft')"),
    "type": FieldSpec("enum", "'Regular'"),
    "language": FieldSpec("enum", "'EXPRESSION'"),
    "region": FieldSpec("enum", "'USA'"),
    "instrument_type": FieldSpec("enum", "'Equity'"),
    "universe": FieldSpec("enum", "a.settings->>'universe'"),
    "neutralization": FieldSpec("enum", "a.settings->>'neutralization'"),
    "pasteurization": FieldSpec("enum", "a.settings->>'pasteurize'"),
    "delay": FieldSpec("number", "(a.settings->>'delay')::numeric"),
    "decay": FieldSpec("number", "(a.settings->>'decay')::numeric"),
    "truncation": FieldSpec("number", "(a.settings->>'truncation')::numeric"),
    "book_size": FieldSpec("number", "(a.settings->>'book_size')::numeric"),
    "sharpe": FieldSpec("number", _latest("sharpe")),
    "returns": FieldSpec("number", _latest("returns")),
    "turnover": FieldSpec("number", _latest("turnover")),
    "drawdown": FieldSpec("number", _latest("mdd")),
    "margin": FieldSpec("number", _latest("margin")),
    "fitness": FieldSpec("number", _latest("fitness")),
    "date_created": FieldSpec("date", "(a.created_at AT TIME ZONE 'America/New_York')::date"),
    "date_submitted": FieldSpec("date", "(a.updated_at AT TIME ZONE 'America/New_York')::date"),
}

_SQL_OPS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "eq": "=", "neq": "<>"}
_ALLOWED_OPS: dict[str, set[str]] = {
    "number": {"gt", "gte", "lt", "lte", "eq", "neq", "between"},
    "date": {"gt", "gte", "lt", "lte", "eq", "neq", "between"},
    "text": {"contains", "eq", "neq", "startswith"},
    "enum": {"in", "eq", "neq"},
    "tag": {"in", "contains"},
}


class AlphaFilter(BaseModel):
    field: Literal[
        "id", "name", "tag", "status", "type", "language", "region", "instrument_type", "universe",
        "neutralization", "pasteurization", "delay", "decay", "truncation", "book_size", "sharpe",
        "returns", "turnover", "drawdown", "margin", "fitness", "date_created", "date_submitted",
    ]
    op: FilterOp
    value: float | str | list[float | str] = Field(...)


def _as_list(v: Any) -> list[Any]:
    return v if isinstance(v, list) else [v]


def build_filter_sql(filters: list[AlphaFilter], first_param: int) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    idx = first_param

    def add(value: Any) -> str:
        nonlocal idx
        params.append(value)
        idx += 1
        return f"${idx - 1}"

    for f in filters:
        spec = FIELDS[f.field]
        if f.op not in _ALLOWED_OPS[spec.kind]:
            raise ValueError(f"Toán tử '{f.op}' không áp dụng cho '{f.field}'")

        if spec.kind == "tag":
            tags = [str(x) for x in _as_list(f.value)]
            if f.op == "in":
                ph = add(tags)
                clauses.append(
                    "EXISTS (SELECT 1 FROM research.alpha_tag ft "
                    "WHERE ft.alpha_id = a.id AND ft.tag = ANY(" + ph + "::text[]))"
                )
            else:
                ph = add(f"%{tags[0]}%")
                clauses.append(
                    "EXISTS (SELECT 1 FROM research.alpha_tag ft "
                    "WHERE ft.alpha_id = a.id AND ft.tag ILIKE " + ph + ")"
                )
        elif spec.kind == "number" or spec.kind == "date":
            conv = float if spec.kind == "number" else dt.date.fromisoformat
            cast = "numeric" if spec.kind == "number" else "date"
            if f.op == "between":
                vals = _as_list(f.value)
                if len(vals) != 2:
                    raise ValueError("'between' cần đúng 2 giá trị")
                lo, hi = add(conv(str(vals[0]))), add(conv(str(vals[1])))
                clauses.append(f"({spec.expr} BETWEEN {lo}::{cast} AND {hi}::{cast})")
            else:
                ph = add(conv(str(_as_list(f.value)[0])))
                clauses.append(f"({spec.expr} {_SQL_OPS[f.op]} {ph}::{cast})")
        elif spec.kind == "text":
            text = str(_as_list(f.value)[0])
            if f.op == "contains":
                clauses.append(f"({spec.expr} ILIKE {add('%' + text + '%')})")
            elif f.op == "startswith":
                clauses.append(f"({spec.expr} ILIKE {add(text + '%')})")
            else:
                clauses.append(f"(lower({spec.expr}) {_SQL_OPS[f.op]} lower({add(text)}))")
        else:
            vals = [str(x) for x in _as_list(f.value)]
            if f.op == "in":
                clauses.append(f"({spec.expr} = ANY({add(vals)}::text[]))")
            else:
                clauses.append(f"({spec.expr} {_SQL_OPS[f.op]} {add(vals[0])})")
    return clauses, params


async def filter_options(conn, user_id: int) -> dict[str, list[str]]:
    tags = await conn.fetch(
        "SELECT DISTINCT t.tag FROM research.alpha_tag t JOIN research.alpha a ON a.id = t.alpha_id "
        "WHERE a.user_id = $1 ORDER BY t.tag", user_id)
    settings_cols = {
        "universe": "universe", "neutralization": "neutralization", "pasteurization": "pasteurize",
    }
    out: dict[str, list[str]] = {"tag": [r["tag"] for r in tags]}
    for key, json_key in settings_cols.items():
        rows = await conn.fetch(
            "SELECT DISTINCT a.settings->>$2 AS v FROM research.alpha a "
            "WHERE a.user_id = $1 AND a.settings->>$2 IS NOT NULL ORDER BY v", user_id, json_key)
        out[key] = [r["v"] for r in rows]
    states = await conn.fetch(
        "SELECT DISTINCT COALESCE(ast.state, 'draft') AS v FROM research.alpha a "
        "LEFT JOIN research.alpha_state ast ON ast.alpha_id = a.id WHERE a.user_id = $1 ORDER BY v", user_id)
    out["status"] = [r["v"] for r in states]
    out["type"] = ["Regular"]
    out["language"] = ["EXPRESSION"]
    out["region"] = ["USA"]
    return out
