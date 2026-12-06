"""Guard: mọi data test dbt được khai phải đã chạy ở một bước nào đó của DAG market_data_modeling.

    dbt parse --no-partial-parse --target-path /tmp/dbt-target-guard ...
    python -m pipelines.modeling.test_coverage_guard \
        --manifest /tmp/dbt-target-guard/manifest.json \
        --run-results <run_results của bước standardize> <run_results của bước curated>

dbt chỉ chạy những test có trong manifest nó dựng và những test selector chọn; thiếu ở đâu thì nó
vẫn trả 0. Hai lần đã xảy ra: 2026-10-10 selector bỏ năm singular test, 2026-10-12 manifest dựng
lại từng phần (partial parse) thiếu 87 test, cả hai DagRun đều xanh. Guard so danh sách test của
một bản parse sạch với những test thật sự có kết quả, nên bắt được cả hai kiểu.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Iterable

RUN_ELSEWHERE = frozenset(
    {
        "test.alpha_lakehouse_dbt.assert_curated_asof_picks_right_version",
        "test.alpha_lakehouse_dbt.assert_curated_no_lookahead",
    }
)


def _is_curated_node(node_id: str, manifest: dict[str, Any]) -> bool:
    node = manifest.get("nodes", {}).get(node_id)
    if node:
        tags = set(node.get("tags") or [])
        fqn = node.get("fqn") or []
        schema = node.get("schema", "")
        name = node.get("name", "")
        return (
            "layer::curated" in tags
            or "curated" in fqn
            or schema == "curated"
            or name.startswith("curated_")
            or name.startswith("__fam_")
            or name == "__spine_daily"
        )
    short = node_id.split(".")[-1]
    return short.startswith("curated_") or short.startswith("__fam_") or short == "__spine_daily"


def _parent_matches(p: str, selected_set: set[str], manifest: dict[str, Any]) -> bool:
    if p in selected_set or p.split(".")[-1] in selected_set:
        return True
    p_node = manifest.get("nodes", {}).get(p)
    if p_node and (p_node.get("name") in selected_set or p_node.get("alias") in selected_set):
        return True
    return False


def get_declared_tests(
    manifest: dict[str, Any],
    selection: Iterable[str] | None = None,
    curated_ran: bool = True,
) -> set[str]:
    all_tests = {
        unique_id for unique_id, node in manifest["nodes"].items() if node.get("resource_type") == "test"
    }

    selected_set = set(selection) if selection is not None else None
    declared = set()

    for unique_id in all_tests:
        node = manifest["nodes"][unique_id]
        parents = set((node.get("depends_on") or {}).get("nodes") or [])
        if node.get("attached_node"):
            parents.add(node["attached_node"])

        model_parents = {
            p for p in parents
            if p.startswith("model.")
            or manifest.get("nodes", {}).get(p, {}).get("resource_type") == "model"
        }

        if not curated_ran:
            has_curated_parent = any(_is_curated_node(p, manifest) for p in model_parents)
            if has_curated_parent:
                continue

        if selected_set is not None:
            if model_parents:
                if all(_parent_matches(p, selected_set, manifest) for p in model_parents):
                    declared.add(unique_id)
            else:
                if any(_parent_matches(p, selected_set, manifest) for p in parents):
                    declared.add(unique_id)
        else:
            declared.add(unique_id)

    return declared


def unrun_tests(
    manifest: dict[str, Any],
    run_results: Iterable[dict[str, Any]],
    allowed: frozenset[str],
    selection: Iterable[str] | None = None,
    curated_ran: bool | None = None,
) -> list[str]:
    all_tests = {
        unique_id for unique_id, node in manifest["nodes"].items() if node.get("resource_type") == "test"
    }
    stale = sorted(allowed - all_tests)
    if stale:
        raise ValueError(f"exempted test(s) no longer declared in the dbt project: {stale}")

    run_results_list = list(run_results)
    if curated_ran is None:
        has_curated_in_results = any(
            _is_curated_node(r.get("unique_id", ""), manifest)
            for step in run_results_list
            for r in step.get("results", [])
            if r.get("status") != "skipped"
        )
        if has_curated_in_results:
            curated_ran = True
        elif selection is not None:
            has_curated_in_selection = any(
                _is_curated_node(s, manifest) or s.startswith("curated_") or s.startswith("__fam_")
                for s in selection
            )
            curated_ran = has_curated_in_selection
        else:
            curated_ran = True

    declared = get_declared_tests(manifest, selection=selection, curated_ran=curated_ran)

    ran = {
        result["unique_id"]
        for step in run_results_list
        for result in step.get("results", [])
        if result.get("status") != "skipped"
    }
    return sorted(declared - ran - allowed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--run-results", type=Path, nargs="+", required=True)
    parser.add_argument("--selection", nargs="*", default=None)
    parser.add_argument("--curated-ran", type=lambda x: x.lower() in ("true", "1", "yes"), default=None)
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    steps = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in args.run_results
        if path.exists()
    ]
    curated_paths = [p for p in args.run_results if "curated" in p.name]
    if args.curated_ran is not None:
        curated_ran = args.curated_ran
    elif curated_paths:
        curated_ran = any(p.exists() for p in curated_paths)
    else:
        curated_ran = None

    missing = unrun_tests(manifest, steps, RUN_ELSEWHERE, selection=args.selection, curated_ran=curated_ran)

    effective_curated_ran = curated_ran if curated_ran is not None else True
    declared_tests = get_declared_tests(manifest, selection=args.selection, curated_ran=effective_curated_ran)
    declared_count = len(declared_tests)
    exempt_count = len(RUN_ELSEWHERE & declared_tests)

    print(f"data tests run: {declared_count - exempt_count - len(missing)} / {declared_count}")
    if missing:
        print(f"{len(missing)} declared data test(s) were not run by any step:")
        for unique_id in missing:
            print(f"  {unique_id}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
