from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql import functions as F
from pyspark.sql.types import DateType, StringType, StructField, StructType
from pyspark.sql.window import Window

from pipelines.raw.scd2.units import Delivery

HISTORY_COLUMNS = ("valid_from_run", "valid_to_run", "load_mode")
STATUS = "_scd2_status"


@dataclass
class UnitCounts:
    rows_delivered: int
    rows_refused: int
    rows_duplicate: int
    refused_age_p50: int | None
    refused_age_p90: int | None
    refused_age_max: int | None


class ContractViolation(ValueError):
    pass


def with_attr_hash(df: DataFrame, hash_columns) -> DataFrame:
    payload = F.to_json(F.struct(*[F.col(c) for c in hash_columns]), {"ignoreNullFields": "false"})
    return df.withColumn("attr_hash", F.xxhash64(payload))


def dedupe_within_run(df: DataFrame, key) -> DataFrame:
    key = list(key)
    per_key = df.groupBy(*key).agg(F.countDistinct("attr_hash").alias("_hashes"))
    clashes = per_key.filter(F.col("_hashes") > 1).limit(5).collect()
    if clashes:
        sample = [{k: row[k] for k in key} for row in clashes]
        raise ContractViolation(f"same key, different content within one run: {sample}")

    order_cols = [c for c in ("requested_at", "landing_key") if c in df.columns]
    if order_cols:
        order_exprs = [F.col(c).asc_nulls_last() for c in order_cols]
    else:
        non_key = [c for c in df.columns if c not in key]
        order_exprs = [F.to_json(F.struct(*[F.col(c) for c in non_key])).asc()]

    w = Window.partitionBy(*(key + ["attr_hash"])).orderBy(*order_exprs)
    return df.withColumn("_rn", F.row_number().over(w)).filter(F.col("_rn") == 1).drop("_rn")


def effective_unit(
    parts: list[tuple[Delivery, DataFrame, date | None]],
    key: list[str],
    origin_col: str,
    scope_col: str | None,
) -> tuple[DataFrame, DataFrame, UnitCounts]:
    key = list(key)
    if not parts:
        raise ValueError("parts không được để trống")

    spark = parts[0][1].sparkSession
    total_delivered = 0
    total_duplicate = 0
    total_refused = 0
    refused_age_dfs: list[DataFrame] = []
    covered_entries: list[tuple[str | None, date | None]] = []
    content_so_far: DataFrame | None = None

    for d, df, floor in parts:
        count_delivered = df.count()
        total_delivered += count_delivered

        if "attr_hash" not in df.columns:
            raise ValueError(
                "DataFrame trong parts thiếu cột attr_hash; caller phải tính attr_hash "
                "qua with_attr_hash(df, hash_columns) trước khi gọi effective_unit"
            )

        df_deduped = dedupe_within_run(df, key)
        count_deduped = df_deduped.count()
        total_duplicate += (count_delivered - count_deduped)

        if floor is not None and origin_col in df_deduped.columns:
            floor_lit = F.lit(floor).cast("date")
            origin_dt = F.col(origin_col).cast("date")
            is_refused = origin_dt < floor_lit

            refused_df = df_deduped.filter(is_refused)
            accepted_df = df_deduped.filter(~is_refused)

            count_refused = refused_df.count()
            total_refused += count_refused

            if count_refused > 0:
                run_lit = F.lit(d.run_date).cast("date")
                refused_age_dfs.append(
                    refused_df.select(F.datediff(run_lit, origin_dt).alias("age"))
                )
        else:
            accepted_df = df_deduped

        if "load_mode" not in accepted_df.columns:
            if "_delivery_mode" in accepted_df.columns:
                accepted_df = accepted_df.withColumn("load_mode", F.col("_delivery_mode"))
            else:
                accepted_df = accepted_df.withColumn("load_mode", F.lit(d.mode))
        if "_delivery_mode" in accepted_df.columns:
            accepted_df = accepted_df.drop("_delivery_mode")

        conds = []
        if d.scope_keys and scope_col and scope_col in accepted_df.columns:
            conds.append(F.col(scope_col).isin(list(d.scope_keys)))
        if floor is not None and origin_col in accepted_df.columns:
            conds.append(F.col(origin_col).cast("date") >= F.lit(floor).cast("date"))

        if conds:
            in_region = conds[0]
            for c in conds[1:]:
                in_region = in_region & c
        else:
            in_region = F.lit(True)
        in_region = F.coalesce(in_region, F.lit(False))

        if content_so_far is None:
            content_so_far = accepted_df
        else:
            if d.mode != "incremental":
                content_so_far = content_so_far.filter(~in_region).unionByName(accepted_df, allowMissingColumns=True)
            else:
                content_so_far = content_so_far.join(accepted_df.select(*key), on=key, how="left_anti").unionByName(accepted_df, allowMissingColumns=True)

        if d.mode != "incremental":
            if d.scope_keys:
                for sk in d.scope_keys:
                    covered_entries.append((sk, floor))
            else:
                covered_entries.append((None, floor))

    if refused_age_dfs:
        combined_refused = refused_age_dfs[0]
        for next_ref in refused_age_dfs[1:]:
            combined_refused = combined_refused.unionByName(next_ref)

        stats = combined_refused.agg(
            F.percentile_approx("age", 0.5).alias("p50"),
            F.percentile_approx("age", 0.9).alias("p90"),
            F.max("age").alias("max_age"),
        ).collect()[0]

        p50 = int(stats["p50"]) if stats["p50"] is not None else None
        p90 = int(stats["p90"]) if stats["p90"] is not None else None
        max_age = int(stats["max_age"]) if stats["max_age"] is not None else None
    else:
        p50 = None
        p90 = None
        max_age = None

    counts = UnitCounts(
        rows_delivered=total_delivered,
        rows_refused=total_refused,
        rows_duplicate=total_duplicate,
        refused_age_p50=p50,
        refused_age_p90=p90,
        refused_age_max=max_age,
    )

    covered_schema = StructType([
        StructField("scope_value", StringType(), True),
        StructField("origin_floor", DateType(), True),
    ])
    covered_df = spark.createDataFrame(covered_entries, covered_schema).distinct()

    return content_so_far, covered_df, counts


def apply_run(
    current: DataFrame | None = None,
    content: DataFrame | None = None,
    *args,
    key: list[str] | tuple[str, ...] | None = None,
    run_date: date | None = None,
    covered: DataFrame | None = None,
    origin_col: str = "origin_date",
    scope_col: str | None = None,
    existing: DataFrame | None = None,
    delivered: DataFrame | None = None,
    load_mode: Any = None,
    full_snapshot: bool = False,
    scope: frozenset[str] | Iterable[str] | None = None,
) -> DataFrame:
    if current is None and existing is not None:
        current = existing
    if content is None and delivered is not None:
        content = delivered

    if len(args) > 0:
        arg0 = args[0]
        if isinstance(arg0, date):
            run_date = arg0
            if len(args) > 1 and key is None:
                key = args[1]
            if len(args) > 2 and covered is None:
                covered = args[2]
            if len(args) > 3:
                origin_col = args[3]
            if len(args) > 4:
                scope_col = args[4]
        else:
            if key is None:
                key = arg0
            if len(args) > 1 and run_date is None:
                run_date = args[1]
            if len(args) > 2:
                if isinstance(args[2], DataFrame):
                    if covered is None:
                        covered = args[2]
                else:
                    if load_mode is None:
                        load_mode = args[2]
            if len(args) > 3:
                if isinstance(args[3], bool):
                    full_snapshot = args[3]
                elif isinstance(args[3], str):
                    origin_col = args[3]
            if len(args) > 4:
                if isinstance(args[4], (list, tuple, set, frozenset)):
                    scope = args[4]
                elif isinstance(args[4], (str, type(None))):
                    scope_col = args[4]
            if len(args) > 5:
                scope_col = args[5]

    if key is None:
        raise ValueError("key là bắt buộc trong apply_run")
    key = list(key)
    if run_date is None:
        raise ValueError("run_date là bắt buộc trong apply_run")
    run = F.lit(run_date).cast("date")

    if scope_col is None and covered is None:
        scope_col = "series_id"

    if content is None:
        raise ValueError("content/delivered là bắt buộc trong apply_run")

    if "load_mode" in content.columns:
        incoming = (content
                    .withColumn("valid_from_run", run)
                    .withColumn("valid_to_run", F.lit(None).cast("date")))
    else:
        mode_val = load_mode if load_mode is not None else "incremental"
        mode_expr = mode_val if isinstance(mode_val, F.Column) else F.lit(mode_val)
        incoming = (content
                    .withColumn("valid_from_run", run)
                    .withColumn("valid_to_run", F.lit(None).cast("date"))
                    .withColumn("load_mode", mode_expr))

    if "_delivery_mode" in incoming.columns:
        incoming = incoming.drop("_delivery_mode")

    if "attr_hash" not in incoming.columns:
        raise ValueError(
            "content/incoming thiếu cột attr_hash; caller phải tính attr_hash "
            "qua with_attr_hash(df, hash_columns) trước khi gọi apply_run"
        )

    if current is None:
        return incoming.withColumn(STATUS, F.lit("new"))

    if STATUS in current.columns:
        current = current.drop(STATUS)

    if "_delivery_mode" in current.columns:
        current = current.drop("_delivery_mode")

    if covered is None and scope is not None and scope_col and scope_col in current.columns:
        scope_list = list(scope)
        if len(scope_list) > 0:
            in_scope_cond = F.col(scope_col).isin(scope_list)
            existing_in = current.filter(in_scope_cond)
            existing_out = current.filter(~in_scope_cond)

            applied_in = apply_run(
                existing_in,
                incoming.drop("valid_from_run", "valid_to_run", "load_mode"),
                key=key,
                run_date=run_date,
                load_mode=load_mode,
                full_snapshot=full_snapshot,
                scope=None,
                scope_col=scope_col,
            )
            columns = current.columns + [STATUS]
            out_tagged = existing_out.withColumn(STATUS, F.lit("carried")).select(*columns)
            return applied_in.select(*columns).unionByName(out_tagged)

    cur_active = current.filter(F.col("valid_to_run").isNull())
    history = current.filter(F.col("valid_to_run").isNotNull()).withColumn(STATUS, F.lit("carried"))

    if "attr_hash" not in cur_active.columns:
        raise ValueError(
            "current table thiếu cột attr_hash; bảng hiện hành phải có cột attr_hash"
        )

    cur_hash = cur_active.select(*key, F.col("attr_hash").alias("_cur_hash"))
    tagged = incoming.join(cur_hash, on=key, how="left").withColumn(
        STATUS,
        F.when(F.col("_cur_hash").isNull(), "new")
        .when(F.col("_cur_hash") != F.col("attr_hash"), "changed")
        .otherwise("unchanged"),
    ).drop("_cur_hash")

    changed_keys = tagged.filter(F.col(STATUS) == "changed").select(*key)
    unchanged_keys = tagged.filter(F.col(STATUS) == "unchanged").select(*key)

    closed = (cur_active.join(changed_keys, on=key, how="left_semi")
              .withColumn("valid_to_run", run).withColumn(STATUS, F.lit("closed")))

    candidate = (cur_active.join(changed_keys, on=key, how="left_anti")
                 .join(unchanged_keys.withColumn("_u", F.lit(1)), on=key, how="left"))

    if covered is not None:
        cov_rows = covered.collect()
        conds = []
        for r in cov_rows:
            s_val = r["scope_value"]
            f_val = r["origin_floor"]
            if s_val is None:
                s_cond = F.lit(True)
            else:
                s_cond = (F.col(scope_col) == s_val) if (scope_col and scope_col in candidate.columns) else F.lit(False)
            if f_val is None:
                f_cond = F.lit(True)
            else:
                f_cond = (F.col(origin_col).cast("date") >= F.lit(f_val).cast("date")) if (origin_col and origin_col in candidate.columns) else F.lit(False)
            conds.append(s_cond & f_cond)

        if conds:
            in_covered = conds[0]
            for c in conds[1:]:
                in_covered = in_covered | c
        else:
            in_covered = F.lit(False)
        in_covered = F.coalesce(in_covered, F.lit(False))

        kept_current = (
            candidate.withColumn(
                "valid_to_run",
                F.when(F.col("_u").isNotNull(), F.col("valid_to_run"))
                .when(in_covered, run)
                .otherwise(F.col("valid_to_run")),
            )
            .withColumn(
                STATUS,
                F.when(F.col("_u").isNotNull(), "unchanged")
                .when(in_covered, "removed")
                .otherwise("carried"),
            )
            .drop("_u")
        )
    else:
        if full_snapshot:
            kept_current = (candidate.join(changed_keys, on=key, how="left_anti")
                            .withColumn("valid_to_run", F.when(F.col("_u").isNotNull(), F.col("valid_to_run")).otherwise(run))
                            .withColumn(STATUS, F.when(F.col("_u").isNotNull(), "unchanged").otherwise("removed"))
                            .drop("_u"))
        else:
            kept_current = (candidate.join(changed_keys, on=key, how="left_anti")
                            .withColumn(STATUS, F.when(F.col("_u").isNotNull(), "unchanged").otherwise("carried"))
                            .drop("_u"))

    inserted = tagged.filter(F.col(STATUS).isin("new", "changed"))
    columns = current.columns + [STATUS]
    return (history.select(*columns)
            .unionByName(closed.select(*columns))
            .unionByName(kept_current.select(*columns))
            .unionByName(inserted.select(*columns)))


def undo_run(
    existing: DataFrame,
    run_date: date,
    scope: frozenset[str] | Iterable[str] | None = None,
    scope_col: str = "series_id",
) -> DataFrame:
    run = F.lit(run_date).cast("date")
    if scope is None or (isinstance(scope, (list, tuple, set, frozenset)) and len(scope) == 0):
        return (existing.filter(F.col("valid_from_run") != run)
                .withColumn("valid_to_run", F.when(F.col("valid_to_run") == run, F.lit(None).cast("date")).otherwise(F.col("valid_to_run"))))

    scope_list = list(scope)
    if scope_col not in existing.columns:
        return (existing.filter(F.col("valid_from_run") != run)
                .withColumn("valid_to_run", F.when(F.col("valid_to_run") == run, F.lit(None).cast("date")).otherwise(F.col("valid_to_run"))))

    in_scope = F.col(scope_col).isin(scope_list)
    return (existing.filter(~(in_scope & (F.col("valid_from_run") == run)))
            .withColumn("valid_to_run", F.when(in_scope & (F.col("valid_to_run") == run), F.lit(None).cast("date")).otherwise(F.col("valid_to_run"))))


def run_counts(applied: DataFrame) -> dict[str, int]:
    row = applied.agg(
        F.count(F.when(F.col(STATUS) == "new", 1)).alias("new"),
        F.count(F.when(F.col(STATUS) == "changed", 1)).alias("changed"),
        F.count(F.when(F.col(STATUS) == "unchanged", 1)).alias("unchanged"),
        F.count(F.when(F.col(STATUS) == "carried", 1)).alias("carried"),
        F.count(F.when(F.col(STATUS) == "closed", 1)).alias("closed"),
        F.count(F.when(F.col(STATUS) == "removed", 1)).alias("removed"),
    ).collect()[0]
    return {status: int(row[status]) for status in ("new", "changed", "unchanged", "carried", "closed", "removed")}

