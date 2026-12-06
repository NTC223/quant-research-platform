from __future__ import annotations

from infra.airflow.dags.factory import build_bootstrap_dag

lakehouse_bootstrap = build_bootstrap_dag()
