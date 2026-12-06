import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import pytest

from alpha_dsl import DAG, compile_alpha, load_catalog_dir, merge_dags
from alpha_engine.asof_evaluator import cut_safe, live_peak, prune_dag
from app.pool.batch_plan import (
    BatchPlan,
    STACK_CHUNK_ROWS,
    _est_ram_gb,
    est_subgraph_ram_gb,
    oversize_alphas,
    plan_batches,
    plan_waves,
)
from app.pool.frame import _merge_basis

ROOT = Path(__file__).resolve().parents[4]
CATALOG = load_catalog_dir(ROOT / "configs" / "fields")


def _compile(source: str, alpha_id: str) -> dict:
    return compile_alpha(source, alpha_id, field_catalog=CATALOG).to_dict()


def test_disjoint_alphas_split_into_batches():
    art1 = _compile("close > 5", "a1")
    art2 = _compile("volume > 1000", "a2")
    arts = {"a1": art1, "a2": art2}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)

    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}
    alpha_outputs = {1: merged.outputs["a1.final"], 2: merged.outputs["a2.final"]}

    cells = (1024 ** 3) // (8 * 15)

    shared_nodes, batches = plan_batches(
        dag, alpha_outputs, todo, cells=cells, ram_gb=1.5, basis=basis
    )

    assert shared_nodes == []
    assert len(batches) == 2

    b1, b2 = batches[0], batches[1]
    assert b1.batch_no == 1
    assert b2.batch_no == 2
    assert sorted(b1.alpha_ids + b2.alpha_ids) == [1, 2]
    assert b1.est_ram_gb <= 1.5
    assert b2.est_ram_gb <= 1.5
    assert isinstance(b1.alpha_ids[0], int)


def test_common_node_becomes_shared():
    arts = {}
    for i in range(1, 21):
        arts[f"a{i}"] = _compile(f"rank(close) + {i}", f"a{i}")

    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)

    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}
    alpha_outputs = {i: merged.outputs[f"a{i}.final"] for i in range(1, 21)}

    rank_node_id = None
    for n in dag["nodes"]:
        if n.get("ref") == "rank":
            rank_node_id = n["id"]
            break
    assert rank_node_id is not None

    cells = int(0.1 * (1024 ** 3) / (8 * 15))

    shared_nodes, batches = plan_batches(
        dag, alpha_outputs, todo, cells=cells, ram_gb=1.0, basis=basis
    )

    assert rank_node_id in shared_nodes

    assert len(batches) > 1
    for b in batches:
        assert b.est_ram_gb <= 1.0
        assert rank_node_id not in b.node_ids

    all_alpha_ids = []
    for b in batches:
        all_alpha_ids.extend(b.alpha_ids)
    assert sorted(all_alpha_ids) == list(range(1, 21))


def test_batch_respects_ram_budget():
    arts = {}
    for i in range(1, 11):
        arts[f"a{i}"] = _compile(f"returns + {i}", f"a{i}")

    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)

    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}
    alpha_outputs = {i: merged.outputs[f"a{i}.final"] for i in range(1, 11)}

    cells = int(0.1 * (1024 ** 3) / (8 * 15))

    shared_nodes, batches = plan_batches(
        dag, alpha_outputs, todo, cells=cells, ram_gb=0.7, basis=basis
    )

    for b in batches:
        assert b.est_ram_gb <= 0.7

    assert len(batches) == 2

    with pytest.raises(Exception):
        batches[0].batch_no = 999  # type: ignore[misc]


def test_oversize_cluster_own_batch(caplog):
    art1 = _compile("close + 1", "a1")
    art2 = _compile("volume + 2", "a2")
    arts = {"a1": art1, "a2": art2}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)

    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}
    alpha_outputs = {1: merged.outputs["a1.final"], 2: merged.outputs["a2.final"]}

    cells = (1024 ** 3) // (8 * 15)

    with caplog.at_level(logging.WARNING):
        shared_nodes, batches = plan_batches(
            dag, alpha_outputs, todo, cells=cells, ram_gb=0.5, basis=basis
        )

    assert len(batches) == 2
    assert batches[0].alpha_ids == [1] or batches[0].alpha_ids == [2]
    assert batches[1].alpha_ids == [1] or batches[1].alpha_ids == [2]

    assert any("oversize" in record.message.lower() for record in caplog.records)


def test_no_shared_gen_inside_stack():
    exprs = [
        "ts_mean(close > 5, 5)",
        "ts_mean(close > 5, 10)",
    ]
    arts = {f"a{i+1}": _compile(expr, f"a{i+1}") for i, expr in enumerate(exprs)}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)

    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}
    alpha_outputs = {1: merged.outputs["a1.final"], 2: merged.outputs["a2.final"]}

    gt_node_id = None
    for n in dag["nodes"]:
        if n.get("ref") == ">":
            gt_node_id = n["id"]
            break
    assert gt_node_id is not None

    cells = (1024 ** 3) // (8 * 15)

    shared_nodes, batches = plan_batches(
        dag, alpha_outputs, todo, cells=cells, ram_gb=1.0, basis=basis
    )

    assert gt_node_id not in shared_nodes


def test_shared_nodes_are_cut_safe():
    exprs = [
        "rank(close) + 1",
        "rank(close) + 2",
        "ts_mean(close > 5, 5)",
        "ts_mean(close > 5, 10)",
        "ts_mean(rank(close), 5)",
    ]
    arts = {f"a{i+1}": _compile(expr, f"a{i+1}") for i, expr in enumerate(exprs)}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)

    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}
    alpha_outputs = {i + 1: merged.outputs[f"a{i+1}.final"] for i in range(len(exprs))}

    cells = int(0.5 * (1024 ** 3) / 8)

    safe = cut_safe(dag, basis)

    shared_nodes, batches = plan_batches(
        dag, alpha_outputs, todo, cells=cells, ram_gb=1.0, basis=basis
    )

    for sn in shared_nodes:
        assert sn in safe, f"Node {sn} trong shared_nodes không thuộc cut_safe"

    assert set(shared_nodes).issubset(safe)


def test_plan_invariant_to_input_order():
    exprs = [
        ("a1", "rank(close) + 1"),
        ("a2", "rank(close) + 2"),
        ("a3", "returns * 2"),
        ("a4", "returns * 3"),
        ("a5", "volume > 100"),
        ("a6", "close - open"),
    ]
    arts = {aid: _compile(expr, aid) for aid, expr in exprs}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)
    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}

    base_alpha_outputs = {
        i + 1: merged.outputs[f"a{i+1}.final"] for i in range(len(exprs))
    }
    cells = int(0.2 * (1024 ** 3) / 8)

    base_shared, base_batches = plan_batches(
        dag, base_alpha_outputs, todo, cells=cells, ram_gb=1.0, basis=basis
    )

    keys = list(base_alpha_outputs.keys())
    permutations = [
        list(reversed(keys)),
        [keys[2], keys[0], keys[4], keys[1], keys[5], keys[3]],
        [keys[5], keys[4], keys[3], keys[2], keys[1], keys[0]],
        [keys[1], keys[3], keys[5], keys[0], keys[2], keys[4]],
        [keys[4], keys[1], keys[0], keys[3], keys[5], keys[2]],
        [keys[3], keys[5], keys[1], keys[4], keys[2], keys[0]],
    ]

    for p in permutations:
        perm_outputs = {k: base_alpha_outputs[k] for k in p}
        sn, batches = plan_batches(
            dag, perm_outputs, todo, cells=cells, ram_gb=1.0, basis=basis
        )
        assert sn == base_shared
        assert len(batches) == len(base_batches)
        for b, base_b in zip(batches, base_batches):
            assert b.batch_no == base_b.batch_no
            assert b.alpha_ids == base_b.alpha_ids
            assert b.node_ids == base_b.node_ids
            assert b.est_ram_gb == pytest.approx(base_b.est_ram_gb)


def test_plan_stable_across_hash_seeds():
    worker_script = """
import json, sys
from pathlib import Path
from alpha_dsl import compile_alpha, merge_dags, DAG, load_catalog_dir
from app.pool.batch_plan import plan_batches
from app.pool.frame import _merge_basis

root = Path(sys.argv[1])
cat = load_catalog_dir(root / 'configs' / 'fields')
a1 = compile_alpha('rank(close) + rank(volume)', 'a1', field_catalog=cat).to_dict()
a2 = compile_alpha('rank(close) * rank(volume)', 'a2', field_catalog=cat).to_dict()
merged = merge_dags({'a1': DAG.from_dict(a1['dag']), 'a2': DAG.from_dict(a2['dag'])})
dag = merged.to_dict()
basis = _merge_basis({'a1': a1, 'a2': a2})
todo = {n['id'] for n in dag['nodes'] if n.get('kind') != 'field'}
alpha_outputs = {1: merged.outputs['a1.final'], 2: merged.outputs['a2.final']}
cells = (1024 ** 3) // (8 * 15)
sn, batches = plan_batches(dag, alpha_outputs, todo, cells=cells, ram_gb=3.5, basis=basis)
out = {
    'shared_nodes': sn,
    'batches': [
        {
            'batch_no': b.batch_no,
            'alpha_ids': b.alpha_ids,
            'node_ids': b.node_ids,
            'est_ram_gb': b.est_ram_gb,
        }
        for b in batches
    ],
}
print(json.dumps(out))
"""
    results = []
    seeds = ["0", "1", "12345"]
    for seed in seeds:
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = seed
        env["PYTHONPATH"] = f"{ROOT}:{ROOT / 'packages'}:{ROOT / 'apps' / 'worker'}"
        res = subprocess.run(
            [sys.executable, "-c", worker_script, str(ROOT)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        results.append(json.loads(res.stdout))

    assert results[0] == results[1]
    assert results[1] == results[2]
    assert len(results[0]["shared_nodes"]) == 2


def test_literal_only_sharing_splits_batches():
    art1 = _compile("close > 5", "a1")
    art2 = _compile("volume > 5", "a2")
    arts = {"a1": art1, "a2": art2}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)

    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}
    alpha_outputs = {1: merged.outputs["a1.final"], 2: merged.outputs["a2.final"]}

    cells = 1000
    single_ram = est_subgraph_ram_gb(
        dag, targets=[alpha_outputs[1]], precomputed=[], cells=cells, grid_cols=0, basis=basis
    )
    double_ram = est_subgraph_ram_gb(
        dag, targets=[alpha_outputs[1], alpha_outputs[2]], precomputed=[], cells=cells, grid_cols=0, basis=basis
    )
    assert double_ram > single_ram

    ram_gb = (single_ram + double_ram) / 2.0

    shared_nodes, batches = plan_batches(
        dag, alpha_outputs, todo, cells=cells, ram_gb=ram_gb, basis=basis
    )

    assert shared_nodes == []
    assert len(batches) == 2
    assert sorted(batches[0].alpha_ids + batches[1].alpha_ids) == [1, 2]

    lit_node_id = next(n["id"] for n in dag["nodes"] if n.get("kind") == "literal")
    assert lit_node_id in batches[0].node_ids
    assert lit_node_id in batches[1].node_ids


def test_est_ram_gb_overhead():
    base_ram = _est_ram_gb(10, 1000, overhead=1.0)
    overhead_15_ram = _est_ram_gb(10, 1000, overhead=15.0)
    assert overhead_15_ram == pytest.approx(base_ram * 15.0)

    default_ram = _est_ram_gb(10, 1000)
    assert default_ram == pytest.approx(overhead_15_ram)


def test_est_chain_far_below_node_count():
    expr = "close"
    for _ in range(30):
        expr = f"abs({expr})"
    art = _compile(expr, "chain30")
    dag = art["dag"]
    basis = art["basis"]
    out_id = dag["outputs"]["chain30.final"]

    cells = 1000
    overhead = 15.0
    grid_cols = 0

    est = est_subgraph_ram_gb(
        dag,
        targets=[out_id],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis,
        ram_overhead=overhead,
    )
    old_est = _est_ram_gb(30, cells, overhead=overhead)
    assert est < old_est / 5.0


def test_est_no_stack_term_without_stacked_nodes():
    art_no_stack = _compile("rank(close - open)", "no_stack")
    dag_ns = art_no_stack["dag"]
    basis_ns = art_no_stack["basis"]
    out_ns = dag_ns["outputs"]["no_stack.final"]

    cells = 5000
    grid_cols = 4
    overhead = 12.0

    pruned_ns = prune_dag(dag_ns, targets=[out_ns])
    lp_ns = live_peak(pruned_ns, basis_ns, keep=[out_ns])
    expected_ns = ((lp_ns + grid_cols) * cells * 8) * overhead / (2 ** 30)

    est_ns = est_subgraph_ram_gb(
        dag_ns,
        targets=[out_ns],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis_ns,
        ram_overhead=overhead,
    )
    assert est_ns == pytest.approx(expected_ns)

    art_stack = _compile("ts_sum(close > 5, 3)", "has_stack")
    dag_s = art_stack["dag"]
    basis_s = art_stack["basis"]
    out_s = dag_s["outputs"]["has_stack.final"]

    pruned_s = prune_dag(dag_s, targets=[out_s])
    lp_s = live_peak(pruned_s, basis_s, keep=[out_s])
    base_ram_s = ((lp_s + grid_cols) * cells * 8) * overhead / (2 ** 30)

    w_stack = STACK_CHUNK_ROWS * (1 + 6) * 8
    expected_diff = (w_stack * overhead) / (2 ** 30)

    est_s = est_subgraph_ram_gb(
        dag_s,
        targets=[out_s],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis_s,
        ram_overhead=overhead,
    )
    assert est_s == pytest.approx(base_ram_s + expected_diff)
    assert (est_s - base_ram_s) == pytest.approx(expected_diff)


def test_oversize_alphas_flags_only_heavy_alpha():
    art_light = _compile("close > 5", "a1")
    terms = [f"ts_mean(close, {w})" for w in range(2, 42)]
    art_heavy = _compile(" + ".join(terms), "a2")

    arts = {"a1": art_light, "a2": art_heavy}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)
    alpha_outputs = {1: merged.outputs["a1.final"], 2: merged.outputs["a2.final"]}

    cells = 2000
    grid_cols = 0
    overhead = 15.0

    est1 = est_subgraph_ram_gb(
        dag,
        targets=[alpha_outputs[1]],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis,
        ram_overhead=overhead,
    )
    sub_dag2 = prune_dag(dag, targets=[alpha_outputs[2]])
    safe2 = cut_safe(dag, basis) & {str(n["id"]) for n in sub_dag2.get("nodes", [])}
    est2 = est_subgraph_ram_gb(
        dag,
        targets=[alpha_outputs[2]],
        keep_extra=safe2,
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis,
        ram_overhead=overhead,
    )
    assert est2 > est1

    ram_gb = (est1 + est2) / 2.0
    flagged = oversize_alphas(
        dag,
        alpha_outputs,
        cells=cells,
        grid_cols=grid_cols,
        ram_gb=ram_gb,
        basis=basis,
        ram_overhead=overhead,
    )

    assert 1 not in flagged
    assert 2 in flagged
    assert flagged[2] == pytest.approx(est2)
    assert len(flagged) == 1


def test_unsplittable_cluster_split_by_alpha(caplog):
    gen_inner = "ts_sum(ts_delta(close, 1) > 0, 5)"
    arts = {}
    for i in range(8):
        w = 10 + i
        arts[f"a{i+1}"] = _compile(f"ts_mean({gen_inner}, {w})", f"a{i+1}")

    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)
    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}
    alpha_outputs = {i + 1: merged.outputs[f"a{i+1}.final"] for i in range(8)}

    cells = 1000
    grid_cols = 0
    overhead = 15.0

    ram_3 = est_subgraph_ram_gb(
        dag,
        targets=[alpha_outputs[1], alpha_outputs[2], alpha_outputs[3]],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis,
        ram_overhead=overhead,
    )
    ram_4 = est_subgraph_ram_gb(
        dag,
        targets=[alpha_outputs[1], alpha_outputs[2], alpha_outputs[3], alpha_outputs[4]],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis,
        ram_overhead=overhead,
    )
    assert ram_4 > ram_3
    ram_gb = (ram_3 + ram_4) / 2.0

    with caplog.at_level(logging.WARNING):
        shared_nodes, batches = plan_batches(
            dag,
            alpha_outputs,
            todo,
            cells=cells,
            grid_cols=grid_cols,
            ram_gb=ram_gb,
            basis=basis,
            ram_overhead=overhead,
        )

    assert len(batches) >= 3
    for b in batches:
        assert b.est_ram_gb <= ram_gb

    all_aids = []
    for b in batches:
        all_aids.extend(b.alpha_ids)
    assert sorted(all_aids) == list(range(1, 9))

    assert not any("oversize_cluster_own_batch" in r.message for r in caplog.records)


def test_plan_waves_respects_budget():
    arts = {f"a{i+1}": _compile(f"rank(close + {i+1})", f"a{i+1}") for i in range(12)}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)

    shared_nodes = [
        n["id"]
        for n in dag["nodes"]
        if n.get("ref") == "rank"
    ]
    assert len(shared_nodes) == 12

    cells = 1000
    grid_cols = 0
    overhead = 15.0

    ram_4 = est_subgraph_ram_gb(
        dag,
        targets=shared_nodes[:4],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis,
        ram_overhead=overhead,
    )
    ram_5 = est_subgraph_ram_gb(
        dag,
        targets=shared_nodes[:5],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis,
        ram_overhead=overhead,
    )
    assert ram_5 > ram_4
    ram_gb = (ram_4 + ram_5) / 2.0

    waves = plan_waves(
        dag,
        shared_nodes,
        cells=cells,
        grid_cols=grid_cols,
        ram_gb=ram_gb,
        basis=basis,
        ram_overhead=overhead,
    )

    assert len(waves) >= 3
    all_prev: list[str] = []
    for w in waves:
        w_ram = est_subgraph_ram_gb(
            dag,
            targets=w,
            precomputed=all_prev,
            cells=cells,
            grid_cols=grid_cols,
            basis=basis,
            ram_overhead=overhead,
        )
        assert w_ram <= ram_gb
        all_prev.extend(w)

    flattened = [nid for w in waves for nid in w]
    assert flattened == shared_nodes


def test_est_with_precomputed_stacked_node():
    art1 = _compile("ts_sum(close > 5, 3) + 1", "a1")
    art2 = _compile("ts_sum(close > 5, 3) + 2", "a2")
    arts = {"a1": art1, "a2": art2}
    merged = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts.items()})
    dag = merged.to_dict()
    basis = _merge_basis(arts)

    safe = cut_safe(dag, basis)
    ts_nodes = [n["id"] for n in dag["nodes"] if n.get("ref") == "ts_sum"]
    assert len(ts_nodes) == 1
    ts_node_id = ts_nodes[0]
    assert ts_node_id in safe, "ts_sum(close > 5, 3) phải thuộc cut_safe"

    out1 = merged.outputs["a1.final"]
    out2 = merged.outputs["a2.final"]

    cells = 1000
    overhead = 15.0
    ram_no_pre = est_subgraph_ram_gb(
        dag,
        targets=[out1],
        precomputed=[],
        cells=cells,
        basis=basis,
        ram_overhead=overhead,
    )
    ram_pre = est_subgraph_ram_gb(
        dag,
        targets=[out1],
        precomputed={ts_node_id},
        cells=cells,
        basis=basis,
        ram_overhead=overhead,
    )
    assert ram_pre > 0
    assert ram_pre < ram_no_pre

    todo = {n["id"] for n in dag["nodes"] if n.get("kind") != "field"}
    alpha_outputs = {1: out1, 2: out2}
    ram_both = est_subgraph_ram_gb(
        dag,
        targets=[out1, out2],
        precomputed=[],
        cells=cells,
        basis=basis,
        ram_overhead=overhead,
    )
    ram_gb = 0.5
    assert ram_both > ram_gb > ram_pre

    shared_nodes, batches = plan_batches(
        dag,
        alpha_outputs,
        todo,
        cells=cells,
        ram_gb=ram_gb,
        basis=basis,
        ram_overhead=overhead,
    )
    assert ts_node_id in shared_nodes
    assert len(batches) >= 1
    for b in batches:
        assert b.est_ram_gb <= ram_gb

    art_w1 = _compile("rank(ts_sum(close > 5, 3)) + rank(volume) + 1", "w1")
    art_w2 = _compile("rank(ts_sum(close > 5, 3)) + rank(volume) + 2", "w2")
    arts_w = {"w1": art_w1, "w2": art_w2}
    merged_w = merge_dags({k: DAG.from_dict(v["dag"]) for k, v in arts_w.items()})
    dag_w = merged_w.to_dict()
    basis_w = _merge_basis(arts_w)

    ts_w = [n["id"] for n in dag_w["nodes"] if n.get("ref") == "ts_sum"][0]
    dep_w = [n["id"] for n in dag_w["nodes"] if n.get("ref") == "+"][0]

    ram_wave1 = est_subgraph_ram_gb(
        dag_w,
        targets=[ts_w],
        cells=cells,
        basis=basis_w,
        ram_overhead=overhead,
    )
    ram_wave_both = est_subgraph_ram_gb(
        dag_w,
        targets=[ts_w, dep_w],
        cells=cells,
        basis=basis_w,
        ram_overhead=overhead,
    )
    assert ram_wave_both > ram_wave1

    ram_wave_budget = (ram_wave1 + ram_wave_both) / 2.0
    waves = plan_waves(
        dag_w,
        [ts_w, dep_w],
        cells=cells,
        ram_gb=ram_wave_budget,
        basis=basis_w,
        ram_overhead=overhead,
    )
    assert len(waves) == 2
    assert waves[0] == [ts_w]
    assert waves[1] == [dep_w]
    for w in waves:
        w_ram = est_subgraph_ram_gb(
            dag_w,
            targets=w,
            precomputed=waves[0] if w == waves[1] else [],
            cells=cells,
            basis=basis_w,
            ram_overhead=overhead,
        )
        assert w_ram <= ram_wave_budget


def test_est_stack_block_rows_small_frame():
    overhead = 15.0
    grid_cols = 5
    n_symbols = 10
    days = 20
    cells = n_symbols * days

    art_stack = _compile("ts_sum(close > 5, 3)", "has_stack")
    dag_s = art_stack["dag"]
    basis_s = art_stack["basis"]
    out_s = dag_s["outputs"]["has_stack.final"]

    pruned_s = prune_dag(dag_s, targets=[out_s])
    lp_s = live_peak(pruned_s, basis_s, keep=[out_s])
    base_ram_s = ((lp_s + grid_cols) * cells * 8) * overhead / (2 ** 30)

    block_rows = 1000
    assert block_rows < STACK_CHUNK_ROWS
    expected_w_stack = block_rows * (1 + 6) * 8
    expected_ram = ((lp_s + grid_cols) * cells * 8 + expected_w_stack) * overhead / (2 ** 30)

    est_s = est_subgraph_ram_gb(
        dag_s,
        targets=[out_s],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis_s,
        ram_overhead=overhead,
        n_symbols=n_symbols,
        days=days,
    )
    assert est_s == pytest.approx(expected_ram)
    assert (est_s - base_ram_s) == pytest.approx((expected_w_stack * overhead) / (2 ** 30))

    expected_w_stack_tail = 100 * (1 + 6) * 8
    expected_ram_tail = ((lp_s + grid_cols) * cells * 8 + expected_w_stack_tail) * overhead / (2 ** 30)
    est_tail = est_subgraph_ram_gb(
        dag_s,
        targets=[out_s],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis_s,
        ram_overhead=overhead,
        n_symbols=n_symbols,
        days=days,
        stack_tail={out_s: 2},
    )
    assert est_tail == pytest.approx(expected_ram_tail)


def test_est_stack_block_rows_exceeding_chunk_rows_single_day():
    overhead = 1.0
    grid_cols = 0
    n_symbols = 700_000
    days = 10
    cells = n_symbols * days

    art_stack = _compile("ts_sum(close > 5, 3)", "has_stack")
    dag_s = art_stack["dag"]
    basis_s = art_stack["basis"]
    out_s = dag_s["outputs"]["has_stack.final"]

    pruned_s = prune_dag(dag_s, targets=[out_s])
    lp_s = live_peak(pruned_s, basis_s, keep=[out_s])
    base_ram_s = ((lp_s + grid_cols) * cells * 8) * overhead / (2 ** 30)

    rows_per_day = n_symbols * 5
    assert rows_per_day > STACK_CHUNK_ROWS
    block_rows = rows_per_day
    expected_w_stack = block_rows * (1 + 6) * 8
    expected_ram = ((lp_s + grid_cols) * cells * 8 + expected_w_stack) * overhead / (2 ** 30)

    est_s = est_subgraph_ram_gb(
        dag_s,
        targets=[out_s],
        precomputed=[],
        cells=cells,
        grid_cols=grid_cols,
        basis=basis_s,
        ram_overhead=overhead,
        n_symbols=n_symbols,
        days=days,
    )
    assert est_s == pytest.approx(expected_ram)
    assert (est_s - base_ram_s) == pytest.approx((expected_w_stack * overhead) / (2 ** 30))


def test_est_counts_kept_batch_nodes():
    import polars as pl
    import datetime as dt
    from alpha_engine.asof_evaluator import evaluate_dag_asof_partial
    from alpha_engine import BASIS_PRICE_COL, BASIS_SPLIT_COL
    from alpha_engine.entity import ENTITY_KEY

    expr = "close"
    for i in range(1, 11):
        expr = f"({expr} + {float(i)})"
    art = _compile(expr, "chain10")
    dag = art["dag"]
    basis = art["basis"]
    out_id = str(dag["outputs"]["chain10.final"])

    safe_nodes = cut_safe(dag, basis)
    assert len(safe_nodes) == 10, f"Chuỗi phải có 10 node safe, thực tế: {len(safe_nodes)}"

    cells = 1000
    overhead = 15.0
    grid_cols = 0

    est_only_out = est_subgraph_ram_gb(
        dag,
        targets=[out_id],
        keep_extra=(),
        cells=cells,
        grid_cols=grid_cols,
        basis=basis,
        ram_overhead=overhead,
    )
    est_with_safe = est_subgraph_ram_gb(
        dag,
        targets=[out_id],
        keep_extra=safe_nodes,
        cells=cells,
        grid_cols=grid_cols,
        basis=basis,
        ram_overhead=overhead,
    )

    assert est_with_safe > est_only_out

    pruned = prune_dag(dag, targets=[out_id], precomputed=())
    keep_same = {out_id} | set(safe_nodes)
    expected_peak = live_peak(pruned, basis, keep=keep_same)
    assert expected_peak == 10
    assert live_peak(pruned, basis, keep=[out_id]) < expected_peak

    days = [dt.date(2026, 10, i) for i in range(1, 6)]
    rows = []
    for d in days:
        for s in ["AAPL", "MSFT"]:
            rows.append({
                "date": d,
                ENTITY_KEY: s,
                "close": 100.0,
                BASIS_PRICE_COL: 1.0,
                BASIS_SPLIT_COL: 1.0,
            })
    frame = pl.DataFrame(rows)

    collected, kept = evaluate_dag_asof_partial(
        dag,
        frame,
        basis,
        keep=keep_same,
        release=True,
    )

    all_dag_node_ids = {str(n["id"]) for n in dag.get("nodes", []) if n.get("kind") != "field"}
    node_cols_final = [c for c in collected.columns if c in all_dag_node_ids]

    assert len(node_cols_final) == expected_peak


