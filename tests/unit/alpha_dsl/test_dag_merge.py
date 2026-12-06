import random
from dataclasses import replace

import pytest

from alpha_dsl import (
    DAG,
    DAGMergeConflict,
    analyze,
    build_dag,
    build_pool_dag,
    merge_dags,
    parse,
)


def resolved(source):
    return analyze(parse(source))


def test_dag_from_dict_round_trips_to_dict():
    dag = build_pool_dag({"a": resolved("rank(close) + 5"), "b": resolved("rank(close)")})

    assert DAG.from_dict(dag.to_dict()) == dag


def test_dag_from_dict_restores_children_as_tuple_not_list():
    dag = build_dag(resolved("ts_mean(close, 5) + volume"), "a")

    restored = DAG.from_dict(dag.to_dict())

    assert all(isinstance(node.children, tuple) for node in restored.nodes)


def test_dag_from_dict_handles_nodes_without_ref_or_value():
    dag = build_dag(resolved("close"), "a")

    restored = DAG.from_dict(dag.to_dict())

    field_node = next(node for node in restored.nodes if node.kind == "field")
    assert field_node.ref == "close"
    assert field_node.value is None


def node_by_ref(dag, ref):
    return [node for node in dag.nodes if node.ref == ref]


def test_merge_deduplicates_subexpression_shared_across_alphas():
    dags = [
        build_dag(resolved("x = ts_rank(close, 20); rank(x)"), "a"),
        build_dag(resolved("rank(ts_rank(close, 20))"), "b"),
        build_dag(resolved("rank(ts_rank(close, 20))"), "c"),
    ]

    merged = merge_dags(dags)

    assert len(node_by_ref(merged, "ts_rank")) == 1
    assert len(node_by_ref(merged, "rank")) == 1
    assert merged.outputs["a.final"] == merged.outputs["b.final"] == merged.outputs["c.final"]


def test_merge_agrees_with_build_pool_dag_on_same_programs():
    programs = {
        "a": resolved("rank(ts_mean(close, 5))"),
        "b": resolved("rank(ts_mean(close, 5)) + zscore(volume)"),
    }

    merged = merge_dags([build_dag(program, name) for name, program in programs.items()])
    pooled = build_pool_dag(programs)

    assert {node.id for node in merged.nodes} == {node.id for node in pooled.nodes}
    assert merged.outputs == pooled.outputs


def test_merge_keeps_independent_alphas_separate():
    dags = [
        build_dag(resolved("rank(close)"), "a"),
        build_dag(resolved("zscore(volume)"), "b"),
    ]

    merged = merge_dags(dags)

    assert merged.outputs["a.final"] != merged.outputs["b.final"]
    assert set(merged.outputs) == {"a.final", "b.final"}


def test_merge_raises_when_same_node_id_maps_to_different_content():
    dag = build_dag(resolved("rank(close)"), "a")
    tampered = DAG(
        nodes=tuple(
            replace(node, key=node.key + "-TAMPERED") if node.ref == "rank" else node
            for node in dag.nodes
        ),
        outputs={"b.final": dag.outputs["a.final"]},
    )

    with pytest.raises(DAGMergeConflict):
        merge_dags([dag, tampered])


def test_merge_raises_on_duplicate_output_key():
    dag = build_dag(resolved("rank(close)"), "a")

    with pytest.raises(DAGMergeConflict):
        merge_dags([dag, dag])


def test_merge_of_empty_sequence_is_empty_dag():
    merged = merge_dags([])

    assert merged.nodes == ()
    assert merged.outputs == {}


def test_merge_accepts_a_mapping_of_labels_to_dags():
    dags = {
        "alpha_001": build_dag(resolved("rank(close)"), "a"),
        "alpha_002": build_dag(resolved("zscore(volume)"), "b"),
    }

    merged = merge_dags(dags)

    assert set(merged.outputs) == {"a.final", "b.final"}
    assert merged == merge_dags(list(dags.values()))


def test_merge_of_empty_mapping_is_empty_dag():
    merged = merge_dags({})

    assert merged.nodes == ()
    assert merged.outputs == {}


def test_node_conflict_message_names_the_offending_alpha():
    dag = build_dag(resolved("rank(close)"), "a")
    tampered = DAG(
        nodes=tuple(
            replace(node, key=node.key + "-TAMPERED") if node.ref == "rank" else node
            for node in dag.nodes
        ),
        outputs={"b.final": dag.outputs["a.final"]},
    )

    with pytest.raises(DAGMergeConflict) as excinfo:
        merge_dags({"alpha_good": dag, "alpha_tampered": tampered})

    message = str(excinfo.value)
    assert "alpha_good" in message
    assert "alpha_tampered" in message


def test_duplicate_output_message_names_the_offending_alpha():
    dag = build_dag(resolved("rank(close)"), "a")

    with pytest.raises(DAGMergeConflict) as excinfo:
        merge_dags({"alpha_first": dag, "alpha_second": dag})

    message = str(excinfo.value)
    assert "alpha_first" in message
    assert "alpha_second" in message


def test_unlabelled_conflict_message_falls_back_to_positional_index():
    dag = build_dag(resolved("rank(close)"), "a")

    with pytest.raises(DAGMergeConflict) as excinfo:
        merge_dags([dag, dag])

    message = str(excinfo.value)
    assert "#0" in message
    assert "#1" in message


_FIELDS = ["close", "volume", "vwap", "high", "low", "open", "returns", "adv20"]
_WINDOWS = [5, 10, 20, 60]


def _random_expr(rng, depth):
    if depth <= 0:
        return rng.choice(_FIELDS)
    shape = rng.choice(["ts", "cs", "binary"])
    if shape == "ts":
        return f"ts_mean({_random_expr(rng, depth - 1)}, {rng.choice(_WINDOWS)})"
    if shape == "cs":
        return f"rank({_random_expr(rng, depth - 1)})"
    return f"({_random_expr(rng, depth - 1)} + {_random_expr(rng, depth - 1)})"


def test_merged_dag_is_topologically_ordered_for_random_pools():
    rng = random.Random(20260802)

    for _ in range(50):
        pool_size = rng.randint(2, 8)
        dags = [
            build_dag(resolved(_random_expr(rng, rng.randint(1, 4))), f"a{i}")
            for i in range(pool_size)
        ]

        merged = merge_dags(dags)

        position = {node.id: index for index, node in enumerate(merged.nodes)}
        for index, node in enumerate(merged.nodes):
            for child_id in node.children:
                assert position[child_id] < index, (
                    f"node {node.id} ({node.key}) đứng trước con {child_id} của nó"
                )


def test_merged_dag_contains_every_output_node_of_every_input():
    rng = random.Random(4242)

    for _ in range(20):
        dags = [
            build_dag(resolved(_random_expr(rng, rng.randint(1, 3))), f"a{i}")
            for i in range(rng.randint(2, 5))
        ]

        merged = merge_dags(dags)

        node_ids = {node.id for node in merged.nodes}
        for dag in dags:
            for name, node_id in dag.outputs.items():
                assert merged.outputs[name] == node_id
                assert node_id in node_ids
