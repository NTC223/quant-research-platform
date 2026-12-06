import json

from pyspark.sql import DataFrame, SparkSession


def build_landing_path(
    source: str,
    endpoint: str,
    run_date: str,
    landing_root: str = "s3a://lakehouse/landing",
    slot_id: str | None = None,
) -> str:
    if slot_id:
        return f"{landing_root.rstrip('/')}/{source}/{endpoint}/dt={run_date}/slot={slot_id}"
    return f"{landing_root.rstrip('/')}/{source}/{endpoint}/dt={run_date}"


def landing_path_exists(
    spark: SparkSession,
    source: str,
    endpoint: str,
    run_date: str,
    landing_root: str = "s3a://lakehouse/landing",
    slot_id: str | None = None,
) -> bool:
    path = build_landing_path(source=source, endpoint=endpoint, run_date=run_date, landing_root=landing_root, slot_id=slot_id)
    hadoop_conf = spark.sparkContext._jsc.hadoopConfiguration()
    fs_path = spark.sparkContext._jvm.org.apache.hadoop.fs.Path(path)
    fs = fs_path.getFileSystem(hadoop_conf)
    if not fs.exists(fs_path):
        if slot_id == "manual":
            fallback_path = build_landing_path(source=source, endpoint=endpoint, run_date=run_date, landing_root=landing_root, slot_id=None)
            fs_fallback = spark.sparkContext._jvm.org.apache.hadoop.fs.Path(fallback_path)
            if fs.exists(fs_fallback):
                file_iterator = fs.listFiles(fs_fallback, True)
                while file_iterator.hasNext():
                    p = file_iterator.next().getPath()
                    name = p.getName()
                    if "/slot=" in p.toString():
                        continue
                    if name.endswith(".json") and not name.startswith(("_", ".")):
                        return True
        return False
    file_iterator = fs.listFiles(fs_path, True)
    while file_iterator.hasNext():
        name = file_iterator.next().getPath().getName()
        if name.endswith(".json") and not name.startswith(("_", ".")):
            return True
    return False


def read_landing_envelopes(
    spark: SparkSession,
    source: str,
    endpoint: str,
    run_date: str,
    landing_root: str = "s3a://lakehouse/landing",
    slot_id: str | None = None,
) -> DataFrame:
    path = build_landing_path(source=source, endpoint=endpoint, run_date=run_date, landing_root=landing_root, slot_id=slot_id)
    if slot_id == "manual":
        hadoop_conf = spark.sparkContext._jsc.hadoopConfiguration()
        fs_path = spark.sparkContext._jvm.org.apache.hadoop.fs.Path(path)
        fs = fs_path.getFileSystem(hadoop_conf)
        if not fs.exists(fs_path):
            fallback_path = build_landing_path(source=source, endpoint=endpoint, run_date=run_date, landing_root=landing_root, slot_id=None)
            fs_fallback = spark.sparkContext._jvm.org.apache.hadoop.fs.Path(fallback_path)
            if fs.exists(fs_fallback):
                file_iterator = fs.listFiles(fs_fallback, True)
                matching_files = []
                while file_iterator.hasNext():
                    p = file_iterator.next().getPath()
                    name = p.getName()
                    if "/slot=" not in p.toString() and name.endswith(".json") and not name.startswith(("_", ".")):
                        matching_files.append(p.toString())
                if matching_files:
                    return (
                        spark.read.option("multiLine", "true")
                        .json(matching_files)
                    )
            path = fallback_path
    return (
        spark.read.option("multiLine", "true")
        .option("recursiveFileLookup", "true")
        .option("pathGlobFilter", "[^_]*.json")
        .json(path)
    )


def build_endpoint_path(source: str, endpoint: str, landing_root: str = "s3a://lakehouse/landing") -> str:
    return f"{landing_root.rstrip('/')}/{source}/{endpoint}"


def list_landing_objects(spark: SparkSession, source: str, endpoint: str, landing_root: str = "s3a://lakehouse/landing") -> dict[str, int]:
    path = build_endpoint_path(source=source, endpoint=endpoint, landing_root=landing_root)
    hadoop_conf = spark.sparkContext._jsc.hadoopConfiguration()
    fs_path = spark.sparkContext._jvm.org.apache.hadoop.fs.Path(path)
    fs = fs_path.getFileSystem(hadoop_conf)
    if not fs.exists(fs_path):
        return {}
    found: dict[str, int] = {}
    file_iterator = fs.listFiles(fs_path, True)
    while file_iterator.hasNext():
        status = file_iterator.next()
        found[status.getPath().toString()] = int(status.getModificationTime())
    return found


def read_json_objects(spark: SparkSession, paths: list[str]) -> dict[str, dict]:
    if not paths:
        return {}
    hadoop_conf = spark.sparkContext._jsc.hadoopConfiguration()
    jvm = spark.sparkContext._jvm
    results: dict[str, dict] = {}
    for path_str in paths:
        fs_path = jvm.org.apache.hadoop.fs.Path(path_str)
        fs = fs_path.getFileSystem(hadoop_conf)
        stream = fs.open(fs_path)
        try:
            content_bytes = stream.readAllBytes()
            results[path_str] = json.loads(bytes(content_bytes).decode("utf-8"))
        finally:
            stream.close()
    return results


def read_landing_csv(spark: SparkSession, paths: list[str], multiline: bool = True) -> DataFrame:
    reader = (
        spark.read.option("header", "true")
        .option("quote", '"')
        .option("escape", '"')
        .option("mode", "FAILFAST")
    )
    if multiline:
        reader = reader.option("multiLine", "true")
    return reader.csv(paths)

