import importlib
import inspect
import sys
import pytest


def _main_module():
    return importlib.import_module("app.main")


@pytest.fixture(autouse=True)
def _restore_main_simulation_consumer():
    orig = _main_module().SimulationConsumer
    yield
    _main_module().SimulationConsumer = orig
    sys.modules.pop("app.main_k8s", None)


def test_import_rebinds_main_consumer_to_k8s():
    import app.consumer_k8s
    importlib.import_module("app.main_k8s")
    assert _main_module().SimulationConsumer is app.consumer_k8s.SimulationConsumer


def test_local_consumer_module_untouched():
    import app.consumer, app.consumer_k8s
    importlib.import_module("app.main_k8s")
    assert app.consumer.SimulationConsumer is not app.consumer_k8s.SimulationConsumer


def test_main_uses_module_global_simulation_consumer():
    m = _main_module()
    assert "SimulationConsumer()" in inspect.getsource(m.Worker.start)
    assert "SimulationConsumer" in m.__dict__


def test_sasl_kwargs_empty_protocol_is_plaintext(monkeypatch):
    import app.consumer_k8s as ck
    monkeypatch.setattr(ck.settings, "kafka_security_protocol", "")
    assert ck._kafka_sasl_kwargs() == {}


def test_sasl_kwargs_missing_credentials_raises(monkeypatch):
    import app.consumer_k8s as ck
    monkeypatch.setattr(ck.settings, "kafka_security_protocol", "SASL_PLAINTEXT")
    monkeypatch.setattr(ck.settings, "kafka_sasl_username", "alpha-worker-user")
    monkeypatch.setattr(ck.settings, "kafka_sasl_password", "")
    with pytest.raises(RuntimeError, match="KAFKA_SASL_PASSWORD"):
        ck._kafka_sasl_kwargs()


def test_sasl_kwargs_full(monkeypatch):
    import app.consumer_k8s as ck
    monkeypatch.setattr(ck.settings, "kafka_security_protocol", "SASL_PLAINTEXT")
    monkeypatch.setattr(ck.settings, "kafka_sasl_mechanism", "SCRAM-SHA-512")
    monkeypatch.setattr(ck.settings, "kafka_sasl_username", "alpha-worker-user")
    monkeypatch.setattr(ck.settings, "kafka_sasl_password", "pw")
    assert ck._kafka_sasl_kwargs() == {
        "security_protocol": "SASL_PLAINTEXT",
        "sasl_mechanism": "SCRAM-SHA-512",
        "sasl_plain_username": "alpha-worker-user",
        "sasl_plain_password": "pw",
    }
