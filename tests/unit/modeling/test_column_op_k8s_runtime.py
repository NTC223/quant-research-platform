from __future__ import annotations

import pytest

from pipelines.modeling import column_op as co


def test_default_runtime_keeps_docker_commands(monkeypatch) -> None:
    monkeypatch.delenv("COLUMN_OP_RUNTIME", raising=False)
    assert co.beeline_command("-e", "select 1") == [
        "docker", "exec", "spark-thriftserver", "beeline", "-u", "jdbc:hive2://localhost:10000", "-e", "select 1",
    ]
    assert co.spark_exec_command("sh", "-c", "cat > /tmp/x", stdin=True)[:4] == [
        "docker", "exec", "-i", "spark-thriftserver",
    ]
    assert co.dbt_compile_command("m", {})[:2] == ["docker", "compose"]


def test_k8s_runtime_uses_kubectl_exec_into_spark_master(monkeypatch) -> None:
    monkeypatch.setenv("COLUMN_OP_RUNTIME", "k8s")
    cmd = co.beeline_command("-e", "alter table t rename column a to b")
    assert cmd[:8] == ["kubectl", "exec", "-n", "data", "spark-master-0", "-c", "spark-master", "--"]
    assert "jdbc:hive2://spark-thriftserver:10000" in cmd
    assert "docker" not in cmd
    write = co.spark_exec_command("sh", "-c", "cat > /tmp/column_op.sql", stdin=True)
    assert write[:3] == ["kubectl", "exec", "-i"]


def test_k8s_runtime_runs_dbt_in_container(monkeypatch) -> None:
    monkeypatch.setenv("COLUMN_OP_RUNTIME", "k8s")
    cmd = co.dbt_compile_command("curated_fields_group_daily", {"recompute_from": "1900-01-01"})
    assert cmd[:2] == ["sh", "-c"]
    assert "analytics/dbt" in cmd[2] and "dbt compile --select curated_fields_group_daily" in cmd[2]
    assert "docker" not in cmd[2]
    assert "full-refresh" not in cmd[2]


@pytest.mark.parametrize("value", ["", "compose", "K8S"])
def test_only_exact_k8s_switches_runtime(monkeypatch, value) -> None:
    monkeypatch.setenv("COLUMN_OP_RUNTIME", value)
    assert co.beeline_command()[0] == "docker"
