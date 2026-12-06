from alpha_dsl import analyze, build_dag, build_pool_dag, parse


def resolved(source):
    return analyze(parse(source))


def node_by_ref(dag, ref):
    return [node for node in dag.nodes if node.ref == ref]


def test_deduplicates_repeated_subexpression_inside_one_alpha():
    dag = build_dag(resolved("rank(ts_rank(close, 20)) + rank(ts_rank(close, 20))"))

    assert len(node_by_ref(dag, "ts_rank")) == 1
    assert len(node_by_ref(dag, "rank")) == 1
    assert len(node_by_ref(dag, "+")) == 1


def test_variable_reference_is_alias_to_assignment_node_not_extra_dag_node():
    dag = build_dag(resolved("x = ts_rank(close, 20); rank(x) + rank(x)"))

    assert dag.outputs["alpha.x"] == node_by_ref(dag, "ts_rank")[0].id
    assert len([node for node in dag.nodes if node.kind == "variable"]) == 0
    assert len(node_by_ref(dag, "rank")) == 1


def test_pool_dag_deduplicates_shared_subexpressions_across_alphas():
    dag = build_pool_dag(
        {
            "a": resolved("x = ts_rank(close, 20); rank(x)"),
            "b": resolved("rank(ts_rank(close, 20))"),
            "c": resolved("rank(ts_rank(close, 20))"),
        }
    )

    assert len(node_by_ref(dag, "ts_rank")) == 1
    assert len(node_by_ref(dag, "rank")) == 1
    assert dag.outputs["a.final"] == dag.outputs["b.final"] == dag.outputs["c.final"]


def test_structural_exact_dedup_preserves_operand_order_for_non_commutative_ops():
    dag = build_pool_dag({"a": resolved("close - volume"), "b": resolved("volume - close")})

    minus_nodes = node_by_ref(dag, "-")
    assert len(minus_nodes) == 2
    assert dag.outputs["a.final"] != dag.outputs["b.final"]


def test_normalizes_integer_float_literals_in_dag_keys():
    dag = build_pool_dag({"a": resolved("close + 5"), "b": resolved("close + 5.0")})

    assert dag.outputs["a.final"] == dag.outputs["b.final"]
    assert len([node for node in dag.nodes if node.kind == "literal" and node.value == 5]) == 1


def test_ternary_dag_contains_condition_true_and_false_dependencies():
    dag = build_dag(resolved("close > 0 ? volume : vwap"))
    final_node = next(node for node in dag.nodes if node.id == dag.outputs["alpha.final"])

    assert final_node.kind == "ternary"
    assert len(final_node.children) == 3
    assert len(node_by_ref(dag, ">")) == 1


def test_filter_true_and_filter_false_compile_to_distinct_dag_nodes():
    dag = build_pool_dag(
        {
            "a": resolved("add(close, volume, filter=true)"),
            "b": resolved("add(close, volume, filter=false)"),
        }
    )

    assert dag.outputs["a.final"] != dag.outputs["b.final"]
    add_nodes = node_by_ref(dag, "add")
    assert len(add_nodes) == 2

    def config_child_value(add_node):
        config_node_id = add_node.children[2]
        config_node = next(node for node in dag.nodes if node.id == config_node_id)
        return config_node.value

    values = {config_child_value(node) for node in add_nodes}
    assert values == {True, False}
