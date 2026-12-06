from __future__ import annotations

import pytest

from alpha_dsl.registry import OperatorRegistry
from alpha_engine.polars_ops import POLARS_OPERATORS

CATALOG = {
    "ts_corr", "ts_rank", "ts_backfill", "ts_av_diff", "ts_arg_max", "ts_arg_min",
    "days_from_last_change", "last_diff_value", "ts_count_nans", "ts_product", "ts_scale",
    "ts_zscore", "normalize", "scale", "densify", "reverse", "rank", "group_zscore",
    "group_backfill", "group_neutralize", "group_rank", "group_scale",
    "kth_element", "ts_std_dev", "zscore", "winsorize",
    "bucket", "group_mean", "hump", "quantile", "trade_when", "ts_covariance",
    "ts_quantile", "ts_regression",
    "ts_decay_linear",
}

TRIVIAL = {
    "add": "x + y; filter=True điền 0 trước khi cộng",
    "subtract": "x - y; filter=True điền 0",
    "multiply": "x * y; filter=True điền 1",
    "divide": "x / y, inf -> null",
    "inverse": "1 / x, inf -> null",
    "power": "x ** y, inf -> null",
    "signed_power": "sign(x) · |x|^p -- ba phép có sẵn ghép lại",
    "sqrt": "căn bậc hai, x < 0 -> null",
    "sign": "-1/0/1, null giữ null",
    "abs": "trị tuyệt đối",
    "log": "log tự nhiên, x <= 0 -> null",
    "and": "AND logic, null nếu vế nào null",
    "or": "OR logic, null nếu vế nào null",
    "not": "phủ định logic",
    "if_else": "chọn nhánh theo điều kiện",
    "less": "x < y, so sánh nhỏ hơn",
    "less_equal": "x <= y, so sánh nhỏ hơn hoặc bằng",
    "greater": "x > y, so sánh lớn hơn",
    "greater_equal": "x >= y, so sánh lớn hơn hoặc bằng",
    "equal": "x == y, so sánh bằng",
    "not_equal": "x != y, so sánh khác",
    "is_nan": "x.is_null() -- NaN được biểu diễn bằng null trong engine này",
    "max": "cực đại theo phần tử, null lan",
    "min": "cực tiểu theo phần tử, null lan",
    "ts_delay": "shift d hàng trong symbol",
    "ts_delta": "x - shift(d)",
    "ts_mean": "trung bình lăn",
    "ts_sum": "tổng lăn trong cửa sổ",
    "ts_step": "bộ đếm ngày: i*d với i = 1, 2, ... tính từ ngày đầu khung nạp",
    "pasteurize": (
        "gán null cho mã ngoài universe. KHÔNG có mục nào trong catalog operator -- nó chỉ "
        "được mô tả trong How_to_choose_the_Simulation_Settings.md. Khoảng trống tài liệu "
        "ĐÃ KIỂM, không phải chưa tìm."
    ),
}


def _all_operator_names() -> set[str]:
    return set(OperatorRegistry().names()) | set(POLARS_OPERATORS)


def test_every_operator_is_classified_and_no_gap_remains():
    names = _all_operator_names()
    gap = names - CATALOG - set(TRIVIAL)
    assert gap == set(), (
        f"{len(gap)} operator không có hàng rào đúng-sai nào: {sorted(gap)}. "
        "Thêm test ví dụ catalog vào test_catalog_examples.py rồi đưa tên vào CATALOG, "
        "hoặc đưa vào TRIVIAL KÈM LÝ DO. Không được để trống."
    )


def test_classification_is_a_partition_not_an_overlap():
    assert CATALOG & set(TRIVIAL) == set()


def test_classification_covers_nothing_that_does_not_exist():
    stale = (CATALOG | set(TRIVIAL)) - _all_operator_names()
    assert stale == set(), f"Bảng phủ còn tên không tồn tại: {sorted(stale)}"


@pytest.mark.parametrize("name", sorted(TRIVIAL))
def test_trivial_entries_carry_a_reason(name):
    assert len(TRIVIAL[name].strip()) >= 10, f"{name}: lý do quá ngắn để có nghĩa"


def test_catalog_bucket_is_the_larger_half():
    assert len(CATALOG) == 35
    assert len(TRIVIAL) == 30
    assert len(CATALOG) + len(TRIVIAL) == 65
