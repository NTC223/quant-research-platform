import importlib.util
from pathlib import Path
import subprocess
import sys
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT_PATH = REPO_ROOT / "scripts" / "k8s" / "mem_profile.py"


def _load_mem_profile():
    spec = importlib.util.spec_from_file_location("mem_profile", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["mem_profile"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_recommend_jvm():
    mp = _load_mem_profile()
    rec = mp.recommend(500, 900, 20, jvm=True, sidecar=False)
    assert rec == mp.Rec(608, 1376, 960, 50)


def test_recommend_floor_64():
    mp = _load_mem_profile()
    rec = mp.recommend(30, 40, 1, jvm=False, sidecar=True)
    assert rec == mp.Rec(64, 128, None, 10)


def test_recommend_limit_at_least_2x_request():
    mp = _load_mem_profile()
    rec = mp.recommend(1000, 500, 100, jvm=False, sidecar=False)
    assert rec.mem_request_mi == 1216
    assert rec.mem_limit_mi == 2432
    assert rec.heap_mi is None
    assert rec.cpu_request_m == 150


def test_recommend_floor_limit():
    mp = _load_mem_profile()
    rec = mp.recommend(400, 700, 50, jvm=True, sidecar=False, floor_limit_mi=3500)
    assert rec == mp.Rec(480, 3520, 704, 75)
    assert rec.mem_limit_mi == 3520
    assert rec.heap_mi == 704


def test_workload_of():
    mp = _load_mem_profile()
    assert mp.workload_of("alpha-data-trino-coordinator-7bcdfghjkl-x2v4z") == "alpha-data-trino-coordinator"
    assert mp.workload_of("alpha-airflow-worker-5f8cddd65b-xs9mm") == "alpha-airflow-worker"
    assert mp.workload_of("spark-worker-1") == "spark-worker"
    assert mp.workload_of("vault-0") == "vault"
    assert mp.workload_of("my-cluster-my-cluster-dev-0") == "my-cluster-my-cluster-dev"


def test_parse_summary():
    mp = _load_mem_profile()
    summary = {
        "pods": [
            {
                "podRef": {"namespace": "data", "name": "spark-worker-0"},
                "containers": [
                    {
                        "name": "spark-worker",
                        "memory": {"workingSetBytes": 104857600},
                        "cpu": {"usageNanoCores": 50000000},
                    },
                    {
                        "name": "log-groomer",
                        "memory": {"workingSetBytes": 20971520},
                        "cpu": {"usageNanoCores": 10000000},
                    },
                ],
            },
            {
                "podRef": {"namespace": "data", "name": "spark-master-0"},
                "containers": [
                    {
                        "name": "spark-master",
                        "cpu": {"usageNanoCores": 10000000},
                    }
                ],
            },
        ]
    }
    ts = "2026-10-08T00:00:00Z"
    rows = mp.parse_summary(summary, ts)
    assert len(rows) == 2
    assert rows[0] == (ts, "data", "spark-worker-0", "spark-worker", 104857600, 50000000)
    assert rows[1] == (ts, "data", "spark-worker-0", "log-groomer", 20971520, 10000000)


def test_recommend_cli_end_to_end(tmp_path):
    mp = _load_mem_profile()
    idle_csv = tmp_path / "idle.csv"
    batch_csv = tmp_path / "batch.csv"
    out_csv = tmp_path / "recommendations.csv"

    idle_header = "ts,namespace,pod,container,working_set_bytes,cpu_nano_cores\n"
    idle_content = (
        idle_header
        + "2026-10-08T00:00:00Z,airflow,alpha-airflow-worker-5f8cddd65b-xs9mm,worker,524288000,20000000\n"
        + "2026-10-08T00:00:15Z,airflow,alpha-airflow-worker-5f8cddd65b-xs9mm,worker,524288000,20000000\n"
        + "2026-10-08T00:00:30Z,airflow,alpha-airflow-worker-6a7beeef1c-zt8yy,worker,524288000,20000000\n"
        + "2026-10-08T00:00:00Z,kube-system,coredns-5dd5756b68-ab12c,coredns,10485760,10000000\n"
    )
    idle_csv.write_text(idle_content)

    batch_content = (
        idle_header
        + "2026-10-08T01:00:00Z,airflow,alpha-airflow-worker-5f8cddd65b-xs9mm,worker,943718400,100000000\n"
        + "2026-10-08T01:00:15Z,airflow,alpha-airflow-worker-5f8cddd65b-xs9mm,worker,734003200,80000000\n"
        + "2026-10-08T01:00:30Z,airflow,alpha-airflow-worker-6a7beeef1c-zt8yy,worker,629145600,60000000\n"
        + "2026-10-08T01:00:00Z,kube-system,coredns-5dd5756b68-ab12c,coredns,15728640,20000000\n"
    )
    batch_csv.write_text(batch_content)

    ret = mp.main(["recommend", "--idle", str(idle_csv), "--batch", str(batch_csv), "--out", str(out_csv)])
    assert ret == 0

    import csv
    with open(out_csv, newline="") as f:
        reader = list(csv.DictReader(f))

    assert len(reader) == 1
    row = reader[0]
    assert row["namespace"] == "airflow"
    assert row["workload"] == "alpha-airflow-worker"
    assert row["container"] == "worker"
    assert float(row["p50_idle_mi"]) == pytest.approx(500.0, rel=1e-2)
    assert float(row["peak_batch_mi"]) == pytest.approx(900.0, rel=1e-2)
    assert int(row["mem_request_mi"]) == 608
    assert int(row["mem_limit_mi"]) == 1376
    assert row["heap_mi"] == ""
    assert int(row["cpu_request_m"]) == 50
