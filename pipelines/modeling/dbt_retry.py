from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from pipelines.transient import is_transient


def extract_flag(args: list[str], flag: str) -> str | None:
    for i, a in enumerate(args):
        if a == flag and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(f"{flag}="):
            return a.split("=", 1)[1]
    return None


def resolve_run_results_path(dbt_args: list[str]) -> Path:
    target_path = extract_flag(dbt_args, "--target-path")
    if target_path:
        return Path(target_path) / "run_results.json"
    if os.environ.get("DBT_TARGET_PATH"):
        return Path(os.environ["DBT_TARGET_PATH"]) / "run_results.json"
    project_dir = extract_flag(dbt_args, "--project-dir")
    if project_dir:
        return Path(project_dir) / "target" / "run_results.json"
    return Path("target") / "run_results.json"


def merge_run_results(base: dict | None, new: dict | None) -> dict | None:
    if not base:
        return new
    if not new:
        return base

    merged = dict(new)
    results_map = {r["unique_id"]: r for r in base.get("results", []) if "unique_id" in r}
    for r in new.get("results", []):
        if "unique_id" in r:
            results_map[r["unique_id"]] = r

    seen: set[str] = set()
    merged_results: list[dict] = []
    for r in base.get("results", []):
        uid = r.get("unique_id")
        if uid and uid in results_map:
            merged_results.append(results_map[uid])
            seen.add(uid)
    for r in new.get("results", []):
        uid = r.get("unique_id")
        if uid and uid not in seen:
            merged_results.append(r)
            seen.add(uid)

    merged["results"] = merged_results
    return merged


def run_command(cmd: list[str]) -> tuple[str, int]:
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    output_lines: list[str] = []
    if proc.stdout:
        for line in iter(proc.stdout.readline, ""):
            sys.stdout.write(line)
            sys.stdout.flush()
            output_lines.append(line)
        proc.stdout.close()
    returncode = proc.wait()
    return "".join(output_lines), returncode


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]

    if "--" in argv:
        split_idx = argv.index("--")
        wrapper_args = argv[:split_idx]
        dbt_args = argv[split_idx + 1 :]
    else:
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument("--max-retries", type=int, default=2)
        parser.add_argument("--sleep", type=float, default=30.0)
        parsed, remaining = parser.parse_known_args(argv)
        return run_loop(remaining, parsed.max_retries, parsed.sleep)

    parser = argparse.ArgumentParser(description="dbt retry wrapper for transient errors")
    parser.add_argument("--max-retries", type=int, default=2, help="Số lần retry tối đa (mặc định 2)")
    parser.add_argument("--sleep", type=float, default=30.0, help="Số giây chờ trước mỗi lần retry (mặc định 30)")
    args = parser.parse_args(wrapper_args)

    return run_loop(dbt_args, args.max_retries, args.sleep)


def run_loop(dbt_args: list[str], max_retries: int, sleep_s: float) -> int:
    dbt_bin = shutil.which("dbt") or "dbt"

    if dbt_args and dbt_args[0] == "dbt":
        clean_dbt_args = dbt_args[1:]
    else:
        clean_dbt_args = list(dbt_args)

    initial_cmd = [dbt_bin, *clean_dbt_args]

    retry_flags: list[str] = []
    target_path = extract_flag(clean_dbt_args, "--target-path")
    if target_path:
        retry_flags.extend(["--target-path", target_path])
    project_dir = extract_flag(clean_dbt_args, "--project-dir")
    if project_dir:
        retry_flags.extend(["--project-dir", project_dir])
    profiles_dir = extract_flag(clean_dbt_args, "--profiles-dir")
    if profiles_dir:
        retry_flags.extend(["--profiles-dir", profiles_dir])

    retry_cmd = [dbt_bin, "retry", *retry_flags]
    run_results_path = resolve_run_results_path(clean_dbt_args)

    attempt = 0
    last_returncode = 0
    accumulated_run_results: dict | None = None

    while attempt <= max_retries:
        if attempt == 0:
            current_cmd = initial_cmd
        else:
            if sleep_s > 0:
                time.sleep(sleep_s)
            current_cmd = retry_cmd

        output_str, returncode = run_command(current_cmd)
        last_returncode = returncode

        if run_results_path.exists():
            try:
                curr_data = json.loads(run_results_path.read_text(encoding="utf-8"))
                accumulated_run_results = merge_run_results(accumulated_run_results, curr_data)
            except Exception:
                pass

        if returncode == 0:
            break

        if not is_transient(output_str):
            break

        attempt += 1
        if attempt > max_retries:
            break

    if attempt > 0 and accumulated_run_results is not None:
        try:
            run_results_path.parent.mkdir(parents=True, exist_ok=True)
            run_results_path.write_text(json.dumps(accumulated_run_results, indent=2), encoding="utf-8")
        except Exception as exc:
            sys.stderr.write(f"warning: failed to write merged run_results.json: {exc}\n")

    return last_returncode


if __name__ == "__main__":
    sys.exit(main())
