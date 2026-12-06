import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("wq_translate", ROOT / "scripts" / "dev" / "wq_translate.py")
wq = importlib.util.module_from_spec(_spec)
sys.modules["wq_translate"] = wq
_spec.loader.exec_module(wq)

MAPPING = {
    "total_assets": {"name": "total_assets", "wq_id": "assets", "status": "identical", "note": "Theo nhãn."},
    "close": {"name": "close", "wq_id": "close", "status": "identical", "note": "Cùng tên."},
    "capex": {"name": "capex", "wq_id": "capex", "status": "approx", "note": "Nền tảng mang dấu âm khi chi ra."},
    "net_income": {"name": "net_income", "wq_id": "income", "status": "unverified", "note": "Chưa biết gồm lợi ích thiểu số."},
    "free_cash_flow": {"name": "free_cash_flow", "wq_id": None, "status": "none", "note": "WQ không có."},
    "raw_close": {"name": "raw_close", "wq_id": None, "status": "none", "note": "WQ không có."},
}


def tr(src):
    return wq.translate(src, MAPPING)


def test_renames_field_and_keeps_operators():
    r = tr("rank(ts_delta(total_assets, 5))")
    assert r.text == "rank(ts_delta(assets, 5))"
    assert r.blocked == [] and r.warnings == []


def test_same_name_unchanged_identical_is_silent():
    r = tr("rank(close)")
    assert r.text == "rank(close)" and r.warnings == []


def test_approx_and_unverified_warn_but_translate():
    r = tr("rank(capex) + rank(net_income)")
    assert r.text == "rank(capex) + rank(income)"
    assert {w.name for w in r.warnings} == {"capex", "net_income"}


def test_none_field_blocks_and_is_left_in_place():
    r = tr("rank(free_cash_flow / total_assets)")
    assert r.text == "rank(free_cash_flow / assets)"
    assert [b.name for b in r.blocked] == ["free_cash_flow"]
    assert "cashflow_op" in r.blocked[0].hint


def test_function_names_and_kwargs_not_touched():
    r = tr("ts_mean(close, 5) + group_rank(total_assets, sector, std=2)")
    assert r.text == "ts_mean(close, 5) + group_rank(assets, sector, std=2)"


def test_local_variable_shadowing_a_field_is_not_renamed():
    r = tr("total_assets = close * 2; rank(total_assets)")
    assert r.text == "total_assets = close * 2; rank(total_assets)"


def test_comments_and_strings_untouched():
    r = tr("# total_assets here\nrank(total_assets)")
    assert r.text == "# total_assets here\nrank(assets)"


def test_multiline_positions():
    r = tr("a = total_assets;\nb = total_assets / 2;\nrank(a + b)")
    assert r.text == "a = assets;\nb = assets / 2;\nrank(a + b)"


def test_real_mapping_loads_and_translates():
    m = wq.load_mapping()
    assert wq.translate("rank(cfo)", m).text == "rank(cashflow_op)"
    assert wq.translate("rank(current_assets)", m).text == "rank(assets_curr)"
