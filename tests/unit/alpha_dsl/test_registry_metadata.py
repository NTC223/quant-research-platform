from alpha_dsl import OperatorRegistry


def test_every_operator_has_signature_and_description():
    reg = OperatorRegistry()
    for name in reg.names():
        spec = reg.resolve(name)
        assert spec.signature, f"{name} missing signature"
        assert spec.description, f"{name} missing description"


def test_rank_metadata():
    spec = OperatorRegistry().resolve("rank")
    assert spec.signature == "rank(x, rate=2)"
    assert "cross-sectional" in spec.description.lower()
