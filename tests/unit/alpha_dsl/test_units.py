import pytest

from alpha_dsl.units import DIMENSIONLESS, Unit

P = Unit.parse("CSPrice:1")
PS = Unit.parse("CSPrice:1,CSShare:1")


def test_parse_and_render_roundtrip_sorted():
    assert Unit.parse("CSShare:1, CSPrice:1").render() == "Unit[CSPrice:1,CSShare:1]"
    assert Unit.parse("CSShare:-1").render() == "Unit[CSShare:-1]"


@pytest.mark.parametrize("text", [None, "", "   "])
def test_parse_empty_is_dimensionless(text):
    assert Unit.parse(text) == DIMENSIONLESS
    assert DIMENSIONLESS.render() == "Unit[]"


@pytest.mark.parametrize("text", ["Price:1", "CSPrice", "CSPrice:1.5", "CSPrice:x", "CSPrice:1,CSPrice:2"])
def test_parse_rejects_bad_text(text):
    with pytest.raises(ValueError):
        Unit.parse(text)


def test_parse_drops_zero_exponent():
    assert Unit.parse("CSPrice:0") == DIMENSIONLESS


def test_mul_div_inv():
    assert P.mul(PS).render() == "Unit[CSPrice:2,CSShare:1]"
    assert P.div(P) == DIMENSIONLESS
    assert PS.div(Unit.parse("CSShare:1")).render() == "Unit[CSPrice:1]"
    assert P.inv().render() == "Unit[CSPrice:-1]"


def test_mul_does_not_merge_cs_and_ts():
    ts_p = P.to_ts()
    assert ts_p.render() == "Unit[TSPrice:1]"
    assert ts_p.mul(P).render() == "Unit[CSPrice:1,TSPrice:1]"
    assert ts_p.div(P).render() == "Unit[CSPrice:-1,TSPrice:1]"


def test_to_ts_converts_every_cs_dimension():
    assert P.mul(PS).to_ts().render() == "Unit[TSPrice:2,TSShare:1]"
    assert P.to_ts().to_ts() == P.to_ts()


def test_compatible_merges_cs_and_ts():
    assert P.to_ts().compatible(P)
    assert PS.to_ts().compatible(PS)
    assert P.to_ts().div(P).compatible(DIMENSIONLESS)
    assert not P.compatible(PS)
    assert not P.compatible(DIMENSIONLESS)
