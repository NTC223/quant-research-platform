from dataclasses import dataclass

NAMESPACE: str = "data"
ANNOTATION_WOKE_AT: str = "lakehouse.power/woke-at"

THRIFT_APP_NAME: str = "Thrift JDBC/ODBC Server"

SPARK_MASTER_JSON_URL: str = "http://spark-master.data.svc.cluster.local:8080/json"
SPARK_THRIFT_APPS_URL: str = "http://spark-thriftserver.data.svc.cluster.local:4040/api/v1/applications"
SPARK_THRIFT_HOST: str = "spark-thriftserver.data.svc.cluster.local"
SPARK_THRIFT_PORT: int = 10000

TRINO_BASE_URL: str = "http://alpha-data-trino.data.svc.cluster.local:8080"


@dataclass(frozen=True)
class Target:
    kind: str
    name: str
    awake_replicas: int


@dataclass(frozen=True)
class Component:
    name: str
    targets: tuple[Target, ...]


COMPONENTS: dict[str, Component] = {
    "spark": Component(
        name="spark",
        targets=(
            Target(kind="statefulset", name="spark-master", awake_replicas=1),
            Target(kind="statefulset", name="spark-worker", awake_replicas=3),
            Target(kind="deployment", name="spark-thriftserver", awake_replicas=1),
        ),
    ),
    "trino": Component(
        name="trino",
        targets=(
            Target(kind="deployment", name="alpha-data-trino-coordinator", awake_replicas=1),
        ),
    ),
}
