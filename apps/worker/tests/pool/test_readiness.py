import datetime as dt
import pytest

from app.pool.readiness import (
    alpha_ready,
    fam_of_nodes,
    node_ready,
    ready_through_by_family,
    ready_through_by_field,
)


def test_fam_includes_price_universe():
    dag = {
        "nodes": [
            {"id": "n_close", "kind": "field", "ref": "close", "children": []},
            {"id": "n_lit", "kind": "literal", "value": 5, "children": []},
            {"id": "n_gt", "kind": "binary", "ref": ">", "children": ["n_close", "n_lit"]},
            {"id": "n_pe", "kind": "field", "ref": "pe", "children": []},
            {"id": "n_add", "kind": "binary", "ref": "+", "children": ["n_pe", "n_lit"]},
        ],
        "outputs": {"alpha1.final": "n_gt", "alpha2.final": "n_add"},
    }

    mart_map = {
        "close": "price",
        "pe": "ratios",
    }

    fam = fam_of_nodes(dag, mart_map.get)

    assert fam["n_lit"] == frozenset({"price", "universe"})
    assert fam["n_close"] == frozenset({"price", "universe"})
    assert fam["n_gt"] == frozenset({"price", "universe"})

    assert fam["n_pe"] == frozenset({"ratios", "price", "universe"})
    assert fam["n_add"] == frozenset({"ratios", "price", "universe"})


def test_node_ready():
    fam = frozenset({"price", "universe"})
    d = dt.date(2026, 10, 20)

    ready_through = {
        "price": dt.date(2026, 10, 20),
        "universe": dt.date(2026, 10, 20),
        "ratios": dt.date(2026, 10, 19),
    }
    assert node_ready(fam, ready_through, d) is True

    ready_through_lag = {
        "price": dt.date(2026, 10, 19),
        "universe": dt.date(2026, 10, 20),
    }
    assert node_ready(fam, ready_through_lag, d) is False

    assert node_ready(fam, {"price": dt.date(2026, 10, 20)}, d) is False

    fam_ratios = frozenset({"price", "universe", "ratios"})
    assert node_ready(fam_ratios, ready_through, d) is False
    ready_through["ratios"] = dt.date(2026, 10, 20)
    assert node_ready(fam_ratios, ready_through, d) is True


def test_alpha_ready():
    fam_final = frozenset({"price", "universe"})
    d = dt.date(2026, 10, 20)

    ready_through = {
        "price": dt.date(2026, 10, 20),
        "universe": dt.date(2026, 10, 20),
        "group": dt.date(2026, 10, 19),
    }

    assert alpha_ready(fam_final, None, ready_through, d) is True
    assert alpha_ready(fam_final, "market", ready_through, d) is True

    assert alpha_ready(fam_final, "sector", ready_through, d) is False
    assert alpha_ready(fam_final, "industry", ready_through, d) is False

    ready_through["group"] = dt.date(2026, 10, 20)
    assert alpha_ready(fam_final, "sector", ready_through, d) is True
    assert alpha_ready(fam_final, "industry", ready_through, d) is True


def test_fam_topo_order_key_error():
    dag = {
        "nodes": [
            {"id": "n_gt", "kind": "binary", "ref": ">", "children": ["n_close", "n_lit"]},
            {"id": "n_close", "kind": "field", "ref": "close", "children": []},
            {"id": "n_lit", "kind": "literal", "value": 5, "children": []},
        ],
        "outputs": {"alpha1.final": "n_gt"},
    }
    with pytest.raises(KeyError, match="n_close"):
        fam_of_nodes(dag, lambda ref: "price")


def test_ready_through_key_spaces():
    from pipelines.modeling.build_log import BuildRow

    table_rt = {
        "curated.curated_fields_price_daily": dt.date(2026, 10, 20),
        "curated.curated_fields_vwap_daily": dt.date(2026, 10, 19),
        "curated.curated_fields_group_daily": dt.date(2026, 10, 20),
        "curated.curated_fields_ratios_daily": dt.date(2026, 10, 20),
        "curated.curated_universe_membership": dt.date(2026, 10, 20),
        "curated.curated_macro_daily": dt.date(2026, 10, 18),
    }

    build = BuildRow(
        data_build_id="b1",
        finished_at=dt.datetime.now(dt.timezone.utc),
        snapshot_ids={},
        ready_through=table_rt,
        endpoint_watermark={},
    )

    fam_rt = ready_through_by_family(build)
    assert set(fam_rt.keys()) == {"price", "vwap", "group", "ratios", "universe", "macro"}
    assert fam_rt["price"] == dt.date(2026, 10, 20)
    assert fam_rt["vwap"] == dt.date(2026, 10, 19)
    assert fam_rt["macro"] == dt.date(2026, 10, 18)

    d = dt.date(2026, 10, 20)
    assert node_ready(frozenset({"price", "universe"}), fam_rt, d) is True
    assert node_ready(frozenset({"price", "vwap"}), fam_rt, d) is False
    assert alpha_ready(frozenset({"price"}), "sector", fam_rt, d) is True

    assert node_ready(frozenset({"price", "universe"}), build.ready_through, d) is False
    assert alpha_ready(frozenset({"price"}), "sector", build.ready_through, d) is False

    fields = ["close", "vwap", "vendor_sector"]
    field_rt = ready_through_by_field(build, fields)
    assert set(field_rt.keys()) == {"close", "vwap", "vendor_sector"}
    assert field_rt["close"] == dt.date(2026, 10, 20)
    assert field_rt["vwap"] == dt.date(2026, 10, 19)
    assert field_rt["vendor_sector"] == dt.date(2026, 10, 20)


