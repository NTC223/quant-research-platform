from __future__ import annotations

from pathlib import Path
import re
from typing import Any

_FUNC_MAP = {
    "correlation": "ts_corr",
    "covariance": "ts_covariance",
    "delay": "ts_delay",
    "delta": "ts_delta",
    "decay_linear": "ts_decay_linear",
    "signedpower": "signed_power",
    "ts_argmax": "ts_arg_max",
    "ts_argmin": "ts_arg_min",
    "ts_rank": "ts_rank",
    "sum": "ts_sum",
    "product": "ts_product",
    "stddev": "ts_std_dev",
    "ts_min": "ts_quantile",
    "ts_max": "ts_quantile",
    "indneutralize": "group_neutralize",
    "rank": "rank",
    "scale": "scale",
    "abs": "abs",
    "log": "log",
    "sign": "sign",
}
_GROUP_MAP = {"sector": "sector", "industry": "industry", "subindustry": "industry"}
_WINDOW_ARG = re.compile(r",\s*(\d+)\s*\)")


def translate_101(expr: str) -> str:
    s = expr.strip()
    s = re.sub(
        r"IndClass\.(\w+)",
        lambda m: _GROUP_MAP.get(m.group(1).lower(), "industry"),
        s,
    )

    def fn(m: re.Match) -> str:
        name = m.group(1)
        return _FUNC_MAP.get(name.lower(), name) + "("

    s = re.sub(r"\b([A-Za-z_]+)\s*\(", fn, s)
    s = re.sub(
        r"\badv(\d+)\b",
        lambda m: m.group(0) if m.group(1) in ("20", "30") else f"ts_mean(volume, {m.group(1)})",
        s,
    )
    s = re.sub(r",\s*(\d+)\.\d+\s*\)", lambda m: f", {max(1, int(m.group(1)))})", s)
    s = re.sub(r",\s*0\.\d+\s*\)", ", 1)", s)
    s = re.sub(r"(\d)\.(?!\d)", r"\1.0", s)
    s = re.sub(r"(?<![\d\w])\.(\d)", r"0.\1", s)
    return s


def load_101(doc: Path) -> list[str]:
    out = []
    for line in doc.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^Alpha#(\d+):\s*(.+)$", line.strip())
        if m:
            out.append(translate_101(m.group(2)))
    return out


def load_is_passed(doc: Path) -> list[str]:
    text = doc.read_text(encoding="utf-8")
    blocks = re.findall(r"```\n(.*?)\n```", text, flags=re.S)
    seen: set[str] = set()
    out: list[str] = []
    for b in blocks:
        e = b.strip()
        if e and e not in seen:
            seen.add(e)
            out.append(e)
    return out


def compilable(exprs: list[str], catalog: Any) -> tuple[list[str], list[tuple[str, str]]]:
    from alpha_dsl import compile_alpha

    ok: list[str] = []
    bad: list[tuple[str, str]] = []
    for i, e in enumerate(exprs):
        try:
            compile_alpha(e, f"probe{i}", field_catalog=catalog)
            ok.append(e)
        except Exception as exc:  # noqa: BLE001 - bỏ biểu thức không biên dịch được
            bad.append((e, f"{type(exc).__name__}: {exc}"[:160]))
    return ok, bad


def variant(expr: str, step: int) -> str:
    if step == 0:
        return expr
    ms = list(_WINDOW_ARG.finditer(expr))
    if not ms:
        return f"({expr}) * {1 + 0.01 * step:.2f}"
    m = ms[-1]
    w = int(m.group(1)) + step
    return expr[: m.start()] + f", {w})" + expr[m.end():]


def generate_diverse_alphas(
    n: int,
    catalog: Any,
    bases: list[str],
    universe: str = "TOP3000",
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    from alpha_dsl import DAG, compile_alpha, merge_dags

    alphas: dict[str, dict[str, Any]] = {}
    distinct: set[str] = set()
    i = 0
    tried = 0
    while len(alphas) < n:
        base = bases[tried % len(bases)]
        step = tried // len(bases)
        tried += 1
        expr = variant(base, step)
        try:
            art = compile_alpha(expr, str(i), field_catalog=catalog).to_dict()
        except Exception:  # noqa: BLE001 - biến thể làm hỏng cửa sổ thì bỏ
            continue
        distinct.add(expr)
        alphas[str(i)] = {
            "artifact": art,
            "settings": {
                "neutralization": "none",
                "decay": 1,
                "pasteurize": "off",
                "universe": universe,
            },
            "expression": expr,
        }
        i += 1

    dags = {aid: DAG.from_dict(a["artifact"]["dag"]) for aid, a in alphas.items()}
    merged = merge_dags(dags)
    unmerged = sum(len(d.nodes) for d in dags.values())
    stats = {
        "n_alphas": n,
        "families": len(bases),
        "distinct_expressions": len(distinct),
        "unmerged_nodes": unmerged,
        "merged_nodes": len(merged.nodes),
        "dedup_ratio": round(1 - len(merged.nodes) / unmerged, 4) if unmerged else 0.0,
    }
    return alphas, stats
