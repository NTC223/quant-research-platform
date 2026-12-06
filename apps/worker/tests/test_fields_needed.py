from __future__ import annotations

import pytest
from app.services.fields_needed import fields_needed


def test_adds_vwap_when_execution_price_vwap(monkeypatch):
    monkeypatch.setattr("app.services.fields_needed.EXECUTION_PRICE", "vwap")
    res = fields_needed(["custom_field"], neutralization=None)
    assert isinstance(res, frozenset)
    assert "custom_field" in res
    assert "returns" in res
    assert "close" in res
    assert "vwap" in res


def test_adds_group_when_neutralized():
    res_sector = fields_needed(["close"], neutralization="sector")
    assert "vendor_sector" in res_sector
    assert "fama_industry" not in res_sector
    assert "vendor_industry" not in res_sector

    res_industry = fields_needed(["close"], neutralization="industry")
    assert "fama_industry" in res_industry
    assert "vendor_industry" not in res_industry
    assert "vendor_sector" not in res_industry


def test_group_col_by_neutralization():
    from app.services.fields_needed import GROUP_COL_BY_NEUTRALIZATION
    assert GROUP_COL_BY_NEUTRALIZATION == {
        "sector": "vendor_sector",
        "industry": "fama_industry",
    }


def test_none_neutralization_no_group():
    for neut in (None, "none", "market"):
        res = fields_needed(["close"], neutralization=neut)
        assert "vendor_sector" not in res
        assert "fama_industry" not in res
        assert "vendor_industry" not in res
