from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql.functions import (
    broadcast,
    col,
    current_timestamp,
    explode,
    input_file_name,
    lit,
    regexp_extract,
    to_date,
    trim,
    when,
    sum as spark_sum,
)
from pyspark.sql.types import DecimalType, StructType


def parse_type(type_name: str):
    normalized = type_name.lower()

    if normalized.startswith("decimal("):
        inside = normalized.removeprefix("decimal(").removesuffix(")")
        precision, scale = inside.split(",")
        return DecimalType(int(precision), int(scale))

    return normalized


def root_column(root: str):
    parts = root.split(".")
    result = col(parts[0])

    for part in parts[1:]:
        result = result[part]

    return result


def has_nested_field(schema: StructType, path: str) -> bool:
    current = schema
    for part in path.split("."):
        if not isinstance(current, StructType):
            return False
        field = next((field for field in current.fields if field.name == part), None)
        if field is None:
            return False
        current = field.dataType
    return True


def source_expression(source_field: str, payload_df: DataFrame):
    metadata_sources = {
        "@source": col("source"),
        "@endpoint": col("endpoint"),
        "@run_date": col("run_date"),
        "@partition_key": col("partition_key"),
        "@requested_at": col("requested_at"),
        "@response_status": col("response_status"),
    }

    if source_field in metadata_sources:
        return metadata_sources[source_field]

    payload_path = f"_payload_row.{source_field}"
    if has_nested_field(payload_df.schema, payload_path):
        return col(payload_path)

    return lit(None)


def apply_payload_shape(df: DataFrame, contract: dict[str, Any]) -> DataFrame:
    payload_config = contract.get("payload", {"root": "payload", "explode": True})
    root = payload_config.get("root", "payload")
    should_explode = payload_config.get("explode", True)
    payload_col = root_column(root)

    if should_explode:
        return df.withColumn("_payload_row", explode(payload_col))

    return df.withColumn("_payload_row", payload_col)


def build_raw_dataframe(landing_df: DataFrame, contract: dict[str, Any]) -> DataFrame:
    filtered_df = landing_df.filter(col("response_status") == 200)
    payload_df = apply_payload_shape(filtered_df, contract)
    select_exprs = []

    for column in contract["columns"]:
        target_name = column["name"]
        target_type = parse_type(column["type"])

        if "value" in column:
            expr = lit(column["value"])
        else:
            expr = source_expression(column["source"], payload_df)

        select_exprs.append(expr.cast(target_type).alias(target_name))

    metadata_exprs = {
        "source": col("source").cast("string"),
        "source_endpoint": col("endpoint").cast("string"),
        "run_date": to_date(col("run_date")),
        "partition_key": col("partition_key").cast("string"),
        "requested_at": col("requested_at").cast("timestamp"),
        "response_status": col("response_status").cast("int"),
        "landing_key": input_file_name(),
        "ingested_at": current_timestamp(),
    }

    for column in contract.get("metadata_columns", []):
        name = column["name"]
        if name in metadata_exprs:
            target_type = parse_type(column["type"])
            expr = metadata_exprs[name]
            select_exprs.append(expr.cast(target_type).alias(name))

    return payload_df.select(*select_exprs)


_RUN_DATE_IN_PATH = r"/dt=(\d{4}-\d{2}-\d{2})/"
_MODE_IN_PATH = r"/dt=[^/]+/([^/]+)/"
_PARTITION_KEY_IN_PATH = r"/dt=[^/]+/(.+)\.csv$"


def _csv_column(csv_df: DataFrame, source_field: str):
    if source_field in csv_df.columns:
        return col(f"`{source_field}`")
    return lit(None)


def build_raw_dataframe_from_csv(csv_df: DataFrame, contract: dict[str, Any], requested_at: dict[str, str]) -> DataFrame:
    spark = csv_df.sparkSession
    lookup = spark.createDataFrame(
        [(path, value) for path, value in sorted(requested_at.items())],
        "_landing_key string, _requested_at string",
    )
    keyed = csv_df.withColumn("_landing_key", input_file_name()).join(broadcast(lookup), on="_landing_key", how="left")

    metadata_sources = {
        "@source": lit(contract["source"]),
        "@endpoint": lit(contract["source_endpoint"]),
        "@run_date": regexp_extract(col("_landing_key"), _RUN_DATE_IN_PATH, 1),
        "@mode": regexp_extract(col("_landing_key"), _MODE_IN_PATH, 1),
        "@partition_key": regexp_extract(col("_landing_key"), _PARTITION_KEY_IN_PATH, 1),
        "@requested_at": col("_requested_at"),
        "@landing_key": col("_landing_key"),
    }

    select_exprs = []
    for column in contract["columns"]:
        target_type = parse_type(column["type"])
        if "value" in column:
            expr = lit(column["value"])
        elif column["source"] in metadata_sources:
            expr = metadata_sources[column["source"]]
        else:
            expr = _csv_column(csv_df, column["source"])
        select_exprs.append(expr.cast(target_type).alias(column["name"]))

    metadata_exprs = {
        "source": metadata_sources["@source"],
        "source_endpoint": metadata_sources["@endpoint"],
        "run_date": to_date(metadata_sources["@run_date"]),
        "mode": metadata_sources["@mode"],
        "partition_key": metadata_sources["@partition_key"],
        "requested_at": col("_requested_at").cast("timestamp"),
        "landing_key": col("_landing_key"),
        "ingested_at": current_timestamp(),
    }
    for column in contract.get("metadata_columns", []):
        name = column["name"]
        if name in metadata_exprs:
            expr = metadata_exprs[name]
            select_exprs.append(expr.cast(parse_type(column["type"])).alias(name))

    return keyed.select(*select_exprs)


def cast_loss_counts(csv_df: DataFrame, contract: dict[str, Any]) -> dict[str, int]:
    checks = []
    names = []
    for column in contract["columns"]:
        source = column.get("source")
        if not source or str(source).startswith("@") or source not in csv_df.columns:
            continue
        if str(column["type"]).lower() == "string":
            continue
        raw = col(f"`{source}`")
        lost = when(raw.isNotNull() & (trim(raw) != "") & raw.cast(parse_type(column["type"])).isNull(), 1).otherwise(0)
        checks.append(spark_sum(lost).alias(column["name"]))
        names.append(column["name"])
    if not checks:
        return {}
    row = csv_df.agg(*checks).collect()[0]
    return {name: int(row[name]) for name in names if row[name]}

