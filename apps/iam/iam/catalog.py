from typing import NamedTuple


class Tile(NamedTuple):
    service: str
    title: str
    url: str
    action: str


ACTIONS: tuple[str, ...] = (
    "portal:Access",
    "airflow:Access",
    "flower:Access",
    "minio:Access",
    "spark:Access",
    "trino:Access",
    "grafana:Access",
    "vault:Access",
    "rancher:Access",
    "gitlab:Access",
    "teleport:Access",
    "keycloak:Admin",
    "iam:View",
    "iam:ManageUsers",
    "iam:ManageGroups",
    "iam:ManagePolicies",
    "superset:Access",
)

TILES: tuple[Tile, ...] = (
    Tile("airflow", "Airflow", "https://airflow.sunstack.org", "airflow:Access"),
    Tile("flower", "Flower", "https://flower.sunstack.org", "flower:Access"),
    Tile("gitlab", "GitLab", "https://gitlab.sunstack.org", "gitlab:Access"),
    Tile("minio", "MinIO", "https://minio.sunstack.org", "minio:Access"),
    Tile("spark", "Spark", "https://spark.sunstack.org", "spark:Access"),
    Tile("trino", "Trino", "https://trino.sunstack.org", "trino:Access"),
    Tile("grafana", "Grafana", "https://grafana.sunstack.org", "grafana:Access"),
    Tile("superset", "Superset", "https://superset.sunstack.org", "superset:Access"),
    Tile("vault", "Vault", "https://vault.sunstack.org", "vault:Access"),
    Tile("rancher", "Rancher", "https://rancher.sunstack.org", "rancher:Access"),
    Tile("teleport", "Teleport", "https://teleport.sunstack.org", "teleport:Access"),
    Tile("keycloak", "Keycloak", "https://keycloak.sunstack.org", "keycloak:Admin"),
)

BUILTIN_POLICIES: dict[str, tuple[dict, bool]] = {
    "AdministratorAccess": (
        {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]},
        True,
    ),
    "DataEngineerAccess": (
        {
            "Version": "2026-10-09",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": [
                        "portal:Access",
                        "airflow:Access",
                        "flower:Access",
                        "spark:Access",
                        "trino:Access",
                        "minio:Access",
                        "grafana:Access",
                        "gitlab:Access",
                    ],
                    "Resource": "*",
                }
            ],
        },
        False,
    ),
    "DataAnalystAccess": (
        {
            "Version": "2026-10-09",
            "Statement": [{"Effect": "Allow", "Action": ["portal:Access", "superset:Access"], "Resource": "*"}],
        },
        False,
    ),
}
