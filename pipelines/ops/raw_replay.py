from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import yaml

DEFAULT_EXEC_PREFIX = "kubectl exec -n data spark-master-0 -c spark-master --"
EMPTY_FLAGS = ("--create-missing-as-empty", "--skip-missing-landing")


@dataclass(frozen=True)
class RawJob:
    dataset: str
    contract: str
    extra_flags: tuple[str, ...]


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _enabled_endpoints(sources_config: Path) -> set[tuple[str, str]]:
    out = set()
    for source, cfg in (_load(sources_config).get("sources") or {}).items():
        for endpoint, ep_cfg in ((cfg or {}).get("endpoints") or {}).items():
            if (ep_cfg or {}).get("enabled", False):
                out.add((source, endpoint))
    return out


def plan_jobs(contract_root: Path, sources_config: Path) -> tuple[list[RawJob], list[RawJob]]:
    contract_root = Path(contract_root)
    enabled = _enabled_endpoints(Path(sources_config))
    refs, others = [], []
    for path in sorted(contract_root.glob("*/*.schema.yaml")):
        c = _load(path)
        flags = () if (c["source"], c["source_endpoint"]) in enabled else EMPTY_FLAGS
        job = RawJob(c["dataset"], path.relative_to(contract_root).as_posix(), flags)
        (refs if (c.get("scd2") or {}).get("reference", False) else others).append(job)
    key = lambda j: j.dataset  # noqa: E731
    return sorted(refs, key=key), sorted(others, key=key)


def spark_submit_cmd(
    job: RawJob, run_date: str, exec_prefix: str, pod_contract_root: str = "/workspace/contracts/raw"
) -> list[str]:
    return [
        *shlex.split(exec_prefix),
        "spark-submit",
        "--master", "spark://spark-master:7077",
        "--conf", "spark.executor.cores=2",
        "--conf", "spark.cores.max=2",
        "--conf", "spark.executor.memory=4g",
        "--driver-memory", "512m",
        "/workspace/pipelines/raw/run_batch.py",
        "--contracts-root", pod_contract_root,
        "--contract", f"{pod_contract_root}/{job.contract}",
        *job.extra_flags,
        "--slot-id", "manual",
        "--run-date", run_date,
    ]


def _default_runner(cmd: list[str]) -> int:
    return subprocess.run(cmd).returncode


def run_jobs(
    refs: list[RawJob],
    others: list[RawJob],
    run_date: str,
    exec_prefix: str,
    parallel: int = 1,
    runner: Callable[[list[str]], int] = _default_runner,
) -> dict[str, int]:
    result: dict[str, int] = {j.dataset: -1 for j in [*refs, *others]}
    stop = threading.Event()

    def run_one(job: RawJob) -> None:
        if stop.is_set():
            return
        started = time.monotonic()
        print(f"start {job.dataset}", flush=True)
        rc = runner(spark_submit_cmd(job, run_date, exec_prefix))
        result[job.dataset] = rc
        print(f"end {job.dataset} rc={rc} {time.monotonic() - started:.0f}s", flush=True)
        if rc != 0:
            stop.set()

    for job in refs:
        run_one(job)
    if not stop.is_set():
        with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
            list(pool.map(run_one, others))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipelines.ops.raw_replay")
    parser.add_argument("--run-date", required=True)
    parser.add_argument("--parallel", type=int, default=1, help="số job raw song song; >1 chỉ khi spark-master đủ RAM")
    parser.add_argument("--only", default="", help="chỉ chạy các dataset này (cách nhau dấu phẩy)")
    parser.add_argument("--contracts-root", default="contracts/raw")
    parser.add_argument("--sources-config", default="configs/sources/data_sources.yaml")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    refs, others = plan_jobs(Path(args.contracts_root), Path(args.sources_config))
    if args.only:
        only = {s.strip() for s in args.only.split(",") if s.strip()}
        refs = [j for j in refs if j.dataset in only]
        others = [j for j in others if j.dataset in only]
    exec_prefix = os.environ.get("SPARK_EXEC_PREFIX", DEFAULT_EXEC_PREFIX)

    if args.dry_run:
        for job in [*refs, *others]:
            print(shlex.join(spark_submit_cmd(job, args.run_date, exec_prefix)))
        return 0

    result = run_jobs(refs, others, args.run_date, exec_prefix, parallel=args.parallel)
    for dataset, rc in result.items():
        print(f"{dataset}\trc={rc}")
    return 0 if all(rc == 0 for rc in result.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
