import pytest

import pipelines.landing.ingest as ingest_module


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch):
    monkeypatch.setattr(ingest_module, "_sleep", lambda seconds: None)
