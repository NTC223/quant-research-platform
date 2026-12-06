import polars as pl
from alpha_engine.polars_evaluator import evaluate_dag

PRICE = ("open", "high", "low", "close", "vwap")


def rebased_history(raw: pl.DataFrame, events: list[dict], t) -> pl.DataFrame:
    rows = []
    for row in raw.filter(pl.col("date") <= t).iter_rows(named=True):
        price_k, split_k = 1.0, 1.0
        for e in events:
            if e["security_id"] == row["security_id"] and row["date"] < e["date"] <= t:
                price_k *= e["split_f"] * e["div_f"]
                split_k *= e["split_f"]
        for c in PRICE:
            if row.get(c) is not None:
                row[c] = row[c] * price_k
        if row.get("volume") is not None:
            row["volume"] = row["volume"] / split_k
        rows.append(row)
    return pl.DataFrame(rows, schema=raw.schema).sort(["security_id", "date"])


def oracle_eval(dag: dict, raw: pl.DataFrame, events: list[dict]) -> pl.DataFrame:
    out_id = next(iter(dag["outputs"].values()))
    parts = []
    for t in sorted(raw["date"].unique().to_list()):
        res = evaluate_dag(dag, rebased_history(raw, events, t))
        parts.append(res.filter(pl.col("date") == t).select("date", "security_id", pl.col(out_id).alias("value")))
    return pl.concat(parts).sort(["security_id", "date"])
