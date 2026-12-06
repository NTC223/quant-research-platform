from __future__ import annotations

from datetime import date

from pyspark.sql import DataFrame
from pyspark.sql import functions as F
from pyspark.sql.window import Window

from pipelines.raw.scd2.spec import ResolveSpec

def _window_predicate(d, spec: ResolveSpec):
    far = F.lit("9999-12-31").cast("date")
    if spec.window == "price":
        return d.between(F.col("t.firstpricedate"), F.coalesce(F.col("t.lastpricedate"), far))
    if spec.window == "filing":
        return d.between(F.date_sub(F.col("t.firstpricedate"), 180),
                         F.coalesce(F.date_add(F.col("t.lastpricedate"), 180), far))
    return d >= F.col("t.firstquarter")


def resolve_permaticker(
    df: DataFrame,
    tickers_versions: DataFrame,
    as_of: date | None = None,
    spec: ResolveSpec | None = None,
    *,
    run_date: date | None = None,
) -> tuple[DataFrame, DataFrame]:
    cutoff = as_of if as_of is not None else run_date
    if cutoff is None:
        raise ValueError("resolve_permaticker yêu cầu tham số 'as_of' (hoặc 'run_date')")
    if spec is None:
        raise ValueError("resolve_permaticker yêu cầu tham số 'spec'")

    m = F.lit(cutoff).cast("date")
    pairs = df.select("ticker", spec.date_column).distinct()
    versions = tickers_versions.filter(F.col("source_table").isin(*spec.source_table) & (F.col("valid_from_run") <= m))

    by_ticker = pairs.alias("p").join(versions.alias("t"), F.col("p.ticker") == F.col("t.ticker"), "left")
    d = F.col(f"p.{spec.date_column}")
    rank_expr = F.when(F.col("t.source_table") == spec.source_table[0], 0)
    for idx, tbl in enumerate(spec.source_table[1:], start=1):
        rank_expr = rank_expr.when(F.col("t.source_table") == tbl, idx)
    rank_expr = rank_expr.otherwise(999)

    w = Window.partitionBy(F.col("p.ticker"), F.col(f"p.{spec.date_column}"))
    candidates = (
        by_ticker
        .withColumn("_in_window", F.col("t.permaticker").isNotNull() & _window_predicate(d, spec))
        .withColumn("_current", F.col("t.valid_to_run").isNull() | (F.col("t.valid_to_run") > m))
        .withColumn("_rank", rank_expr)
        .withColumn("_min_rank", F.min(F.when(F.col("_in_window"), rank_expr)).over(w))
        .withColumn("_is_winning_candidate", F.col("_in_window") & (F.col("_rank") == F.col("_min_rank")))
    )

    summary = candidates.groupBy(F.col("p.ticker").alias("ticker"), F.col(f"p.{spec.date_column}").alias(spec.date_column)).agg(
        F.max(F.col("t.permaticker").isNotNull().cast("int")).alias("_has_ticker"),
        F.countDistinct(F.when(F.col("_is_winning_candidate"), F.col("t.permaticker"))).alias("_n_all"),
        F.countDistinct(F.when(F.col("_is_winning_candidate") & F.col("_current"), F.col("t.permaticker"))).alias("_n_current"),
        F.max(F.when(F.col("_is_winning_candidate"), F.col("t.permaticker"))).alias("_any_pt"),
        F.max(F.when(F.col("_is_winning_candidate") & F.col("_current"), F.col("t.permaticker"))).alias("_cur_pt"),
    )
    decided = summary.withColumn(
        "permaticker",
        F.when(F.col("_n_all") == 1, F.col("_any_pt")).when((F.col("_n_all") > 1) & (F.col("_n_current") == 1), F.col("_cur_pt")),
    ).withColumn(
        "reason",
        F.when(F.col("permaticker").isNotNull(), F.lit(None))
        .when(F.col("_has_ticker") == 0, "no_ticker")
        .when(F.col("_n_all") == 0, "outside_window")
        .otherwise("ambiguous"),
    ).select("ticker", spec.date_column, "permaticker", "reason")

    join_cond = (
        F.col("f.ticker").eqNullSafe(F.col("d.ticker"))
        & F.col(f"f.{spec.date_column}").eqNullSafe(F.col(f"d.{spec.date_column}"))
    )
    joined = df.alias("f").join(decided.alias("d"), join_cond, how="left")
    resolved = joined.filter(F.col("d.permaticker").isNotNull()).select("f.*", F.col("d.permaticker"))
    unresolved = joined.filter(F.col("d.permaticker").isNull()).select("f.*", F.col("d.reason"))
    return resolved, unresolved
