from __future__ import annotations

import datetime as dt

from app.pool.node_state import (
    NodeState,
    attach_node_states,
    merge_states,
    node_states_of,
    truncate_error,
    waiting_on_for,
    worse,
)


def test_worse_same_run_takes_worst():
    a = NodeState("n", "computed", run_no=1)
    b = NodeState("n", "failed", run_no=1, error="x")
    assert worse(a, b) == b
    assert worse(b, a) == b


def test_worse_order_is_computed_waiting_not_run_failed():
    order = ["computed", "waiting", "not_run", "failed"]
    for low, high in zip(order, order[1:]):
        assert worse(NodeState("n", low, 1), NodeState("n", high, 1)).state == high


def test_worse_newer_run_overrides():
    old = NodeState("n", "waiting", run_no=1)
    new = NodeState("n", "computed", run_no=2)
    assert worse(old, new) == new
    assert worse(new, old) == new


def test_merge_states_groups_by_node():
    merged = merge_states([
        NodeState("a", "computed", 1),
        NodeState("b", "waiting", 1),
        NodeState("a", "failed", 1),
    ])
    assert merged["a"].state == "failed"
    assert merged["b"].state == "waiting"


def test_waiting_on_for_lists_unready_families():
    d = dt.date(2026, 10, 29)
    got = waiting_on_for(
        frozenset({"fundamental", "price"}),
        {"fundamental": dt.date(2026, 10, 28), "price": d},
        d,
        ["net_income", "assets", "net_income"],
    )
    assert got == {"families": {"fundamental": "2026-10-28"}, "fields": ["assets", "net_income"]}


def test_waiting_on_for_family_without_ready_through():
    d = dt.date(2026, 10, 29)
    assert waiting_on_for(frozenset({"macro"}), {}, d, []) == {"families": {"macro": None}, "fields": []}


def test_truncate_error_limits_2000():
    text = truncate_error(ValueError("x" * 5000))
    assert len(text) == 2000
    assert text.startswith("ValueError: x")


def test_attach_keeps_exception_type():
    exc = ConnectionError("down")
    states = {"n": NodeState("n", "not_run", 1)}
    attach_node_states(exc, states)
    assert node_states_of(exc) == states
    assert node_states_of(ValueError("khác")) == {}
