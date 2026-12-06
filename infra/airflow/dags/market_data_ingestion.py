from __future__ import annotations

from infra.airflow.dags.factory import build_slot_dags

for _dag in build_slot_dags():
    globals()[_dag.dag_id] = _dag
