import threading

import yaml

from pipelines.ops import raw_replay as rr

PREFIX = "kubectl exec -n data spark-master-0 -c spark-master --"


def _contract(root, source, dataset, endpoint, reference=False):
    body = {"dataset": dataset, "source": source, "source_endpoint": endpoint}
    if reference:
        body["scd2"] = {"reference": True}
    path = root / source / f"{dataset}.schema.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(body), encoding="utf-8")


def _sources(path, endpoints):
    sources: dict = {}
    for (source, endpoint), enabled in endpoints.items():
        sources.setdefault(source, {"endpoints": {}})["endpoints"][endpoint] = {"enabled": enabled}
    path.write_text(yaml.safe_dump({"sources": sources}), encoding="utf-8")


def _setup(tmp_path, enabled_daily=True):
    root = tmp_path / "contracts" / "raw"
    _contract(root, "sharadar", "raw_sharadar_tickers", "tickers", reference=True)
    _contract(root, "sharadar", "raw_sharadar_daily", "daily")
    _contract(root, "fred", "raw_fred_series_observations", "series_observations")
    cfg = tmp_path / "data_sources.yaml"
    _sources(cfg, {
        ("sharadar", "tickers"): True,
        ("sharadar", "daily"): enabled_daily,
        ("fred", "series_observations"): True,
    })
    return root, cfg


def test_plan_jobs_reference_first(tmp_path):
    root, cfg = _setup(tmp_path)
    refs, others = rr.plan_jobs(root, cfg)
    assert [j.dataset for j in refs] == ["raw_sharadar_tickers"]
    assert [j.dataset for j in others] == ["raw_fred_series_observations", "raw_sharadar_daily"]
    assert refs[0].contract == "sharadar/raw_sharadar_tickers.schema.yaml"


def test_disabled_endpoint_gets_empty_flags(tmp_path):
    root, cfg = _setup(tmp_path, enabled_daily=False)
    _, others = rr.plan_jobs(root, cfg)
    flags = {j.dataset: j.extra_flags for j in others}
    assert flags["raw_sharadar_daily"] == ("--create-missing-as-empty", "--skip-missing-landing")
    assert flags["raw_fred_series_observations"] == ()


def test_spark_submit_cmd_matches_dag():
    job = rr.RawJob("raw_sharadar_daily", "sharadar/raw_sharadar_daily.schema.yaml", ())
    assert rr.spark_submit_cmd(job, "2026-11-02", PREFIX) == [
        "kubectl", "exec", "-n", "data", "spark-master-0", "-c", "spark-master", "--",
        "spark-submit",
        "--master", "spark://spark-master:7077",
        "--conf", "spark.executor.cores=2",
        "--conf", "spark.cores.max=2",
        "--conf", "spark.executor.memory=4g",
        "--driver-memory", "512m",
        "/workspace/pipelines/raw/run_batch.py",
        "--contracts-root", "/workspace/contracts/raw",
        "--contract", "/workspace/contracts/raw/sharadar/raw_sharadar_daily.schema.yaml",
        "--slot-id", "manual",
        "--run-date", "2026-11-02",
    ]


def test_spark_submit_cmd_includes_flags():
    job = rr.RawJob("d", "s/d.schema.yaml", ("--create-missing-as-empty", "--skip-missing-landing"))
    cmd = rr.spark_submit_cmd(job, "2026-11-02", PREFIX)
    i = cmd.index("--contract")
    assert cmd[i + 2:i + 4] == ["--create-missing-as-empty", "--skip-missing-landing"]


def _jobs(*names):
    return [rr.RawJob(n, f"s/{n}.schema.yaml", ()) for n in names]


class Runner:
    def __init__(self, fail=()):
        self.fail = set(fail)
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, cmd):
        name = cmd[cmd.index("--contract") + 1].rsplit("/", 1)[1].split(".")[0]
        with self.lock:
            self.calls.append(name)
        return 1 if name in self.fail else 0


def test_reference_failure_skips_others():
    runner = Runner(fail={"ref"})
    result = rr.run_jobs(_jobs("ref"), _jobs("a", "b"), "2026-11-02", PREFIX, runner=runner)
    assert result == {"ref": 1, "a": -1, "b": -1}
    assert runner.calls == ["ref"]


def test_failure_stops_new_jobs():
    runner = Runner(fail={"a"})
    result = rr.run_jobs([], _jobs("a", "b", "c"), "2026-11-02", PREFIX, parallel=1, runner=runner)
    assert result == {"a": 1, "b": -1, "c": -1}


def test_all_ok():
    runner = Runner()
    result = rr.run_jobs(_jobs("ref"), _jobs("a", "b", "c"), "2026-11-02", PREFIX, parallel=2, runner=runner)
    assert result == {"ref": 0, "a": 0, "b": 0, "c": 0}


def test_cli_default_parallel_is_one(tmp_path, monkeypatch):
    root, cfg = _setup(tmp_path)
    seen = {}

    def fake_run_jobs(refs, others, run_date, exec_prefix, parallel=99, runner=None):
        seen["parallel"] = parallel
        return {}

    monkeypatch.setattr(rr, "run_jobs", fake_run_jobs)
    assert rr.main(["--run-date", "2026-11-02", "--contracts-root", str(root), "--sources-config", str(cfg)]) == 0
    assert seen["parallel"] == 1
