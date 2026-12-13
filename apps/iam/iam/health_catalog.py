from dataclasses import dataclass
from typing import Literal

WOKE_AT_ANNOTATION = "lakehouse.power/woke-at"


@dataclass(frozen=True)
class Workload:
    kind: Literal["deployment", "statefulset"]
    namespace: str
    name: str


@dataclass(frozen=True)
class K8sCheck:
    workloads: tuple[Workload, ...]
    can_sleep: bool = False


@dataclass(frozen=True)
class HttpCheck:
    url_setting: str
    verify_tls: bool = True


def _d(ns: str, name: str) -> Workload:
    return Workload("deployment", ns, name)


def _s(ns: str, name: str) -> Workload:
    return Workload("statefulset", ns, name)


CHECKS: dict[str, K8sCheck | HttpCheck] = {
    "airflow": K8sCheck(
        (
            _d("airflow", "alpha-airflow-api-server"),
            _d("airflow", "alpha-airflow-scheduler"),
            _d("airflow", "alpha-airflow-worker"),
        )
    ),
    "flower": K8sCheck((_d("airflow", "alpha-airflow-flower"),)),
    "gitlab": HttpCheck("health_url_gitlab"),
    "minio": K8sCheck((_d("data", "alpha-data-minio"),)),
    "spark": K8sCheck(
        (_s("data", "spark-master"), _s("data", "spark-worker"), _d("data", "spark-thriftserver")),
        can_sleep=True,
    ),
    "trino": K8sCheck((_d("data", "alpha-data-trino-coordinator"),), can_sleep=True),
    "grafana": K8sCheck((_d("monitoring", "alpha-monitoring-grafana"),)),
    "superset": K8sCheck((_d("superset", "superset"),)),
    "vault": K8sCheck((_s("vault", "vault"),)),
    "rancher": HttpCheck("health_url_rancher", verify_tls=False),
    "teleport": HttpCheck("health_url_teleport"),
    "keycloak": K8sCheck((_s("auth", "alpha-auth-keycloak"),)),
}
