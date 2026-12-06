import datetime as dt
import json
import math
from functools import partial
from pathlib import Path
from typing import Any, Callable

import numpy as np
import polars as pl

from alpha_dsl import OPERATOR_REGISTRY_VERSION, OperatorRegistry, OperatorSpec, ValueType
from alpha_engine.polars_evaluator import BINARY_DISPATCH, UNARY_DISPATCH, evaluate_dag
from alpha_engine.polars_ops import POLARS_OPERATORS


GOLDEN_PATH = Path(__file__).parent / "operator_semantics_golden.json"

DATES = [dt.date(2024, 1, 2) + dt.timedelta(days=i) for i in range(6)]
SYMBOLS = ["AAA", "BBB", "CCC", "DDD"]


def sample_matrix() -> pl.DataFrame:
    values = [
        [1.0, 2.0, 3.0, 4.0],
        [2.0, 1.0, 4.0, 3.0],
        [3.0, 4.0, 1.0, 2.0],
        [4.0, 3.0, 2.0, 1.0],
        [1.5, 2.5, None, 3.5],
        [5.0, 4.0, 3.0, 2.0],
    ]
    return pl.DataFrame(
        {"date": DATES, **{s: [row[i] for row in values] for i, s in enumerate(SYMBOLS)}}
    )


def sample_matrix_secondary() -> pl.DataFrame:
    values = [
        [4.0, 1.0, 5.0, 2.0],
        [1.0, 5.0, 2.0, 4.0],
        [5.0, None, 4.0, 1.0],
        [2.0, 4.0, 1.0, 5.0],
        [3.5, 1.5, 2.5, 3.5],
        [2.0, 5.0, 4.0, 3.0],
    ]
    return pl.DataFrame(
        {"date": DATES, **{s: [row[i] for row in values] for i, s in enumerate(SYMBOLS)}}
    )


def sample_condition_matrix() -> pl.DataFrame:
    values = [
        [1.0, -1.0, 1.0, -1.0],
        [-1.0, 1.0, -1.0, 1.0],
        [2.5, 2.5, None, 0.0],
        [0.0, 0.0, 2.5, 2.5],
        [1.0, -0.5, 1.0, -0.5],
        [-0.5, 1.0, -0.5, 1.0],
    ]
    return pl.DataFrame(
        {"date": DATES, **{s: [row[i] for row in values] for i, s in enumerate(SYMBOLS)}}
    )


def sample_condition_matrix_secondary() -> pl.DataFrame:
    values = [
        [1.0, 2.5, 0.0, -1.0],
        [2.5, 0.0, 1.0, -0.5],
        [-1.0, 1.0, 2.5, 0.0],
        [1.0, -1.0, -0.5, 1.0],
        [0.0, -0.5, None, 2.5],
        [2.5, 1.0, 2.5, -1.0],
    ]
    return pl.DataFrame(
        {"date": DATES, **{s: [row[i] for row in values] for i, s in enumerate(SYMBOLS)}}
    )


def _universe_matrix() -> pl.DataFrame:
    values = [
        [True, False, True, False],
        [False, True, False, True],
        [True, True, False, False],
        [False, False, True, True],
        [True, False, True, False],
        [False, True, False, True],
    ]
    return pl.DataFrame(
        {"date": DATES, **{s: [row[i] for row in values] for i, s in enumerate(SYMBOLS)}}
    )


def sample_group_field() -> pl.DataFrame:
    values = [
        ["G1", "G1", "G2", "G2"],
        ["G1", "G1", "G2", "G2"],
        ["G1", "G2", "G2", "G1"],
        ["G1", None, "G2", None],
        ["G1", "G1", "G2", "G2"],
        ["G2", "G1", "G1", "G2"],
    ]
    return pl.DataFrame(
        {"date": DATES, **{s: [row[i] for row in values] for i, s in enumerate(SYMBOLS)}}
    )


def _trade_when_exit_matrix() -> pl.DataFrame:
    values = [
        [0.0, 1.0, -0.5, 1.0],
        [-1.0, 0.0, None, 0.0],
        [0.0, -1.0, 1.0, -0.5],
        [1.0, 0.0, -0.5, 0.0],
        [-1.0, 1.0, 0.0, 1.0],
        [1.0, -0.5, 1.0, 0.0],
    ]
    return pl.DataFrame(
        {"date": DATES, **{s: [row[i] for row in values] for i, s in enumerate(SYMBOLS)}}
    )


def _mixed_sign_matrix() -> pl.DataFrame:
    values = [
        [-1.0, 2.0, -3.0, 4.0],
        [2.0, -1.0, 4.0, -3.0],
        [-3.0, 4.0, -1.0, 2.0],
        [4.0, -3.0, 2.0, -1.0],
        [-1.5, 2.5, None, -3.5],
        [5.0, -4.0, 3.0, -2.0],
    ]
    return pl.DataFrame(
        {"date": DATES, **{s: [row[i] for row in values] for i, s in enumerate(SYMBOLS)}}
    )


def _days_from_last_change_matrix() -> pl.DataFrame:
    values = [
        [1.0, 2.0, 3.0, 4.0],
        [1.0, 1.0, 4.0, 3.0],
        [1.0, 1.0, 1.0, 2.0],
        [4.0, 3.0, 1.0, 1.0],
        [4.0, 2.5, None, 1.0],
        [5.0, 2.5, 3.0, 1.0],
    ]
    return pl.DataFrame(
        {"date": DATES, **{s: [row[i] for row in values] for i, s in enumerate(SYMBOLS)}}
    )


ARG_OVERRIDES: dict[str, Callable[[], list]] = {
    "trade_when": lambda: [sample_condition_matrix(), sample_matrix(), _trade_when_exit_matrix()],
    "sign": lambda: [_mixed_sign_matrix()],
    "signed_power": lambda: [_mixed_sign_matrix(), 2],
    "days_from_last_change": lambda: [_days_from_last_change_matrix()],
    "pasteurize": lambda: [sample_matrix(), _universe_matrix()],
}

UNGUARDED: dict[str, str] = {}


CONFIG_VARIANTS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("rank", {"rate": 0}),
    ("normalize", {"useStd": True}),
    ("normalize", {"limit": 1.0}),
    ("scale", {"longscale": 2, "shortscale": 3}),
    ("quantile", {"driver": "cauchy"}),
    ("quantile", {"driver": "uniform"}),
    ("ts_quantile", {"driver": "cauchy"}),
    ("ts_quantile", {"driver": "uniform"}),
    ("kth_element", {"ignore": "none"}),
    ("kth_element", {"ignore": "NaN 0.0"}),
    ("ts_decay_linear", {"dense": False}),
    ("ts_regression", {"lag": 1}),
    *(("ts_regression", {"rettype": k}) for k in range(1, 10)),
    ("add", {"filter": True}),
    ("subtract", {"filter": True}),
    ("multiply", {"filter": True}),
    ("power", {"precise": True}),
    ("bucket", {"buckets": "0.2,0.5,0.7"}),
    ("bucket", {"range": "0.0,1.0,0.1", "skipBoth": True}),
    ("bucket", {"range": "0.0,1.0,0.1", "NaNGroup": True}),
    ("bucket", {"range": "0.0,1.0,0.1", "skipBegin": True}),
    ("bucket", {"range": "0.0,1.0,0.1", "skipEnd": True}),
    ("ts_backfill", {"k": 2}),
    ("quantile", {"sigma": 2.0}),
    ("scale", {"scale": 2}),
    ("ts_rank", {"constant": 1}),
    ("ts_scale", {"constant": 1}),
)


def _variant_key(name: str, overrides: dict[str, Any]) -> str:
    body = ",".join(f"{k}={overrides[k]}" for k in sorted(overrides))
    return f"{name}[{body}]"


CONDITION_PARAMS: dict[str, tuple[str, ...]] = {
    "and": ("x", "y"),
    "or": ("x", "y"),
    "not": ("x",),
    "if_else": ("input1",),
    "trade_when": ("x", "z"),
}

CONFIG_DEFAULT_OVERRIDES: dict[str, dict[str, Any]] = {
    "bucket": {"range": "0.0,1.0,0.1"},
}


def _primary_fixtures() -> dict[ValueType, object]:
    return {
        ValueType.NUMERIC_MATRIX: sample_matrix(),
        ValueType.GROUP_FIELD: sample_group_field(),
        ValueType.SCALAR: 3,
    }


def _secondary_fixtures() -> dict[ValueType, object]:
    return {
        ValueType.NUMERIC_MATRIX: sample_matrix_secondary(),
    }


def _build_args(
    spec: OperatorSpec,
    primary: dict[ValueType, object],
    secondary: dict[ValueType, object],
    config_overrides: dict[str, Any] | None = None,
) -> list:
    overrides = dict(config_overrides or {})
    unknown = set(overrides) - {a.name for a in spec.args}
    if unknown:
        raise AssertionError(
            f"{spec.name}: CONFIG_VARIANTS nhắc tới tham số không có trong chữ ký: "
            f"{sorted(unknown)}."
        )
    counts: dict[ValueType, int] = {}
    args = []
    for arg_spec in spec.args:
        if arg_spec.name in overrides:
            if arg_spec.value_type != ValueType.CONFIG:
                raise AssertionError(
                    f"{spec.name}: chỉ được override tham số CONFIG, "
                    f"'{arg_spec.name}' là {arg_spec.value_type}."
                )
            args.append(overrides.pop(arg_spec.name))
            continue
        if (
            spec.name in CONFIG_DEFAULT_OVERRIDES
            and arg_spec.name in CONFIG_DEFAULT_OVERRIDES[spec.name]
            and not (spec.name == "bucket" and "buckets" in overrides)
        ):
            args.append(CONFIG_DEFAULT_OVERRIDES[spec.name][arg_spec.name])
            continue
        if arg_spec.has_default:
            args.append(arg_spec.default)
            continue
        value_type = arg_spec.value_type
        if value_type == ValueType.CONFIG:
            raise AssertionError(
                f"{spec.name}: tham số CONFIG bắt buộc '{arg_spec.name}' không có "
                "fixture -- thêm một mục vào ARG_OVERRIDES."
            )
        if spec.name in CONDITION_PARAMS and arg_spec.name in CONDITION_PARAMS[spec.name]:
            c_pos = CONDITION_PARAMS[spec.name].index(arg_spec.name)
            if c_pos == 0:
                args.append(sample_condition_matrix())
            elif c_pos == 1:
                args.append(sample_condition_matrix_secondary())
            else:
                raise AssertionError(
                    f"{spec.name}: tham số điều kiện thứ {c_pos + 1} chưa có fixture -- "
                    "thêm một mục vào ARG_OVERRIDES cho operator này."
                )
            continue
        if value_type != ValueType.NUMERIC_MATRIX:
            args.append(primary[value_type])
            continue
        position = counts.get(value_type, 0)
        counts[value_type] = position + 1
        if position == 0:
            args.append(primary[value_type])
        elif position == 1:
            args.append(secondary[value_type])
        else:
            raise AssertionError(
                f"{spec.name}: tham số thứ {position + 1} kiểu {value_type} chưa có "
                "fixture thứ ba -- thêm một mục vào ARG_OVERRIDES cho operator này."
            )
    return args


def _wide_to_tall_col(wide: pl.DataFrame, col: str) -> pl.DataFrame:
    return (
        wide.unpivot(index="date", variable_name="security_id", value_name=col)
        .sort(["security_id", "date"])
    )


def _guard_dataset() -> pl.DataFrame:
    df_x = _wide_to_tall_col(sample_matrix(), "x")
    df_y = _wide_to_tall_col(sample_matrix_secondary(), "y")
    df_g = _wide_to_tall_col(sample_group_field(), "g")
    df_univ = _wide_to_tall_col(_universe_matrix(), "in_universe")
    df_c = _wide_to_tall_col(sample_condition_matrix(), "c")
    df_c2 = _wide_to_tall_col(sample_condition_matrix_secondary(), "c2")
    return (
        df_x.join(df_y, on=["date", "security_id"])
        .join(df_g, on=["date", "security_id"])
        .join(df_univ, on=["date", "security_id"])
        .join(df_c, on=["date", "security_id"])
        .join(df_c2, on=["date", "security_id"])
    )


def build_operator_args(
    name: str, dataset: pl.DataFrame, config_overrides: dict[str, Any] | None = None
) -> tuple[list, pl.DataFrame, list]:
    registry = OperatorRegistry()
    spec = registry.resolve(name)
    if spec is None:
        raise ValueError(f"Unknown operator: {name}")

    if name == "pasteurize":
        return [], dataset, [pl.col("x")]

    if name in ARG_OVERRIDES:
        override_args = ARG_OVERRIDES[name]()
        tall_frame = None
        tall_args = []
        for i, arg in enumerate(override_args):
            if isinstance(arg, pl.DataFrame):
                col = f"__arg{i}"
                piece = _wide_to_tall_col(arg, col)
                tall_frame = piece if tall_frame is None else tall_frame.join(
                    piece, on=["date", "security_id"])
                tall_args.append(pl.col(col))
            else:
                tall_args.append(arg)
        return override_args, tall_frame, tall_args

    overrides = dict(config_overrides or {})

    tall_primary: dict[ValueType, object] = {
        ValueType.NUMERIC_MATRIX: pl.col("x"),
        ValueType.GROUP_FIELD: pl.col("g"),
        ValueType.SCALAR: 3,
    }
    tall_secondary: dict[ValueType, object] = {
        ValueType.NUMERIC_MATRIX: pl.col("y"),
    }
    counts: dict[ValueType, int] = {}
    tall_args = []
    for arg_spec in spec.args:
        if arg_spec.name in overrides:
            val = overrides[arg_spec.name]
            if name == "kth_element" and arg_spec.name == "ignore" and val == "none":
                val = ""
            tall_args.append(val)
            continue
        if (
            name in CONFIG_DEFAULT_OVERRIDES
            and arg_spec.name in CONFIG_DEFAULT_OVERRIDES[name]
            and not (name == "bucket" and "buckets" in overrides)
        ):
            tall_args.append(CONFIG_DEFAULT_OVERRIDES[name][arg_spec.name])
            continue
        if arg_spec.has_default:
            tall_args.append(arg_spec.default)
            continue
        vt = arg_spec.value_type
        if name in CONDITION_PARAMS and arg_spec.name in CONDITION_PARAMS[name]:
            c_pos = CONDITION_PARAMS[name].index(arg_spec.name)
            if c_pos == 0:
                tall_args.append(pl.col("c"))
            elif c_pos == 1:
                tall_args.append(pl.col("c2"))
            else:
                raise AssertionError(f"{name}: condition param '{arg_spec.name}' index {c_pos}")
            continue
        if vt != ValueType.NUMERIC_MATRIX:
            tall_args.append(tall_primary[vt])
            continue
        pos = counts.get(vt, 0)
        counts[vt] = pos + 1
        tall_args.append(tall_primary[vt] if pos == 0 else tall_secondary[vt])

    if name == "ts_regression" and overrides.get("rettype") in (4, 7):
        d_index = next(i for i, arg_spec in enumerate(spec.args) if arg_spec.name == "d")
        tall_args[d_index] = 4

    return [], dataset, tall_args


def build_guarded_operators() -> dict[str, list]:
    primary = _primary_fixtures()
    secondary = _secondary_fixtures()
    registry = OperatorRegistry()
    guarded: dict[str, list] = {}
    for name in sorted(registry.names()):
        if name in UNGUARDED:
            continue
        spec = registry.resolve(name)
        if name in ARG_OVERRIDES:
            args = ARG_OVERRIDES[name]()
            if not spec.variadic and name != "pasteurize" and len(args) != len(spec.args):
                raise AssertionError(
                    f"{name}: ARG_OVERRIDES truyền {len(args)} tham số nhưng chữ ký có "
                    f"{len(spec.args)} ({[a.name for a in spec.args]}). Override phải liệt "
                    "kê đủ mọi tham số, kể cả tham số có default."
                )
            guarded[name] = args
            continue
        guarded[name] = _build_args(spec, primary, secondary)
    return guarded


def _ts_regression_variant_args(
    overrides: dict[str, Any],
    primary: dict[ValueType, object],
    secondary: dict[ValueType, object],
) -> list:
    spec = OperatorRegistry().resolve("ts_regression")
    args = _build_args(spec, primary, secondary, overrides)
    if overrides.get("rettype") in (4, 7):
        d_index = next(i for i, arg_spec in enumerate(spec.args) if arg_spec.name == "d")
        args[d_index] = 4
    return args


VARIANT_ARG_OVERRIDES: dict[
    str, Callable[[dict[str, Any], dict[ValueType, object], dict[ValueType, object]], list]
] = {
    "ts_regression": _ts_regression_variant_args,
}


def build_guarded_variants() -> dict[str, tuple[str, dict[str, Any]]]:
    registry = OperatorRegistry()
    variants: dict[str, tuple[str, dict[str, Any]]] = {}
    for name, overrides in CONFIG_VARIANTS:
        spec = registry.resolve(name)
        assert spec is not None, f"CONFIG_VARIANTS nhắc tới operator không có trong registry: {name}"
        key = _variant_key(name, overrides)
        assert key not in variants, f"Biến thể trùng khoá: {key}"
        variants[key] = (name, overrides)
    return variants


def build_guarded_dispatch() -> dict[str, Callable[[], object]]:
    dataset = _guard_dataset()

    thunks: dict[str, Callable[[], object]] = {}
    for symbol in sorted(BINARY_DISPATCH.keys()):
        if symbol in ("and", "or"):
            dag = {
                "nodes": [
                    {"id": "l", "kind": "field", "ref": "c", "value_type": "NUMERIC_MATRIX"},
                    {"id": "r", "kind": "field", "ref": "c2", "value_type": "NUMERIC_MATRIX"},
                    {"id": "res", "kind": "binary", "ref": symbol, "children": ["l", "r"], "value_type": "NUMERIC_MATRIX"},
                ],
                "outputs": {"res": "res"},
            }
            frame = dataset
        else:
            dag = {
                "nodes": [
                    {"id": "l", "kind": "field", "ref": "x", "value_type": "NUMERIC_MATRIX"},
                    {"id": "r", "kind": "field", "ref": "y", "value_type": "NUMERIC_MATRIX"},
                    {"id": "res", "kind": "binary", "ref": symbol, "children": ["l", "r"], "value_type": "NUMERIC_MATRIX"},
                ],
                "outputs": {"res": "res"},
            }
            frame = dataset
        thunks[f"binary:{symbol}"] = partial(
            lambda d, f: _to_wide(evaluate_dag(d, f), "res"),
            dag,
            frame,
        )

    for symbol in sorted(UNARY_DISPATCH.keys()):
        if symbol == "-":
            dag = {
                "nodes": [
                    {"id": "l", "kind": "field", "ref": "x", "value_type": "NUMERIC_MATRIX"},
                    {"id": "res", "kind": "unary", "ref": "-", "children": ["l"], "value_type": "NUMERIC_MATRIX"},
                ],
                "outputs": {"res": "res"},
            }
            thunks["unary:-"] = partial(
                lambda d, f: _to_wide(evaluate_dag(d, f), "res"),
                dag,
                dataset,
            )
        elif symbol == "not":
            dag = {
                "nodes": [
                    {"id": "l", "kind": "field", "ref": "c", "value_type": "NUMERIC_MATRIX"},
                    {"id": "res", "kind": "unary", "ref": "not", "children": ["l"], "value_type": "NUMERIC_MATRIX"},
                ],
                "outputs": {"res": "res"},
            }
            thunks["unary:not"] = partial(
                lambda d, f: _to_wide(evaluate_dag(d, f), "res"),
                dag,
                dataset,
            )
        else:
            raise AssertionError(
                f"Nhánh unary của evaluator có ký hiệu mới '{symbol}' chưa có fixture "
                "trong build_guarded_dispatch() -- thêm vào đây."
            )

    ternary_dag = {
        "nodes": [
            {"id": "c", "kind": "field", "ref": "c", "value_type": "NUMERIC_MATRIX"},
            {"id": "t", "kind": "field", "ref": "x", "value_type": "NUMERIC_MATRIX"},
            {"id": "f", "kind": "field", "ref": "y", "value_type": "NUMERIC_MATRIX"},
            {"id": "res", "kind": "ternary", "ref": "?:", "children": ["c", "t", "f"], "value_type": "NUMERIC_MATRIX"},
        ],
        "outputs": {"res": "res"},
    }
    thunks["ternary:?:"] = partial(
        lambda d, f: _to_wide(evaluate_dag(d, f), "res"),
        ternary_dag,
        dataset,
    )
    return thunks


def _to_wide(df: pl.DataFrame, col: str) -> pl.DataFrame:
    return df.pivot(on="security_id", index="date", values=col).sort("date")


def _result_thunks() -> dict[str, Callable[[], object]]:
    dataset = _guard_dataset()
    thunks: dict[str, Callable[[], object]] = {}

    for name in build_guarded_operators():
        _, tall_frame, tall_args = build_operator_args(name, dataset)
        thunks[name] = partial(
            lambda f, n, a: _to_wide(f.with_columns(POLARS_OPERATORS[n](*a).alias("__r")), "__r"),
            tall_frame,
            name,
            tall_args,
        )

    for key, (name, ov) in build_guarded_variants().items():
        _, tall_frame, tall_args = build_operator_args(name, dataset, ov)
        thunks[key] = partial(
            lambda f, n, a: _to_wide(f.with_columns(POLARS_OPERATORS[n](*a).alias("__r")), "__r"),
            tall_frame,
            name,
            tall_args,
        )

    thunks.update(build_guarded_dispatch())
    return thunks


def guarded_keys() -> set[str]:
    return set(_result_thunks())


def _snap(value) -> float | None:
    if value is None:
        return None
    f = float(value)
    return None if (math.isnan(f) or math.isinf(f)) else round(f, 10)


def current_semantics() -> dict[str, list[list[float | None]]]:
    snapshot: dict[str, list[list[float | None]]] = {}
    for key, thunk in _result_thunks().items():
        result = thunk()
        data_cols = sorted(c for c in result.columns if c != "date")
        snapshot[key] = [
            [_snap(value) for value in row]
            for row in result.select(data_cols).to_numpy()
        ]
    return snapshot


def test_operator_semantics_match_golden_for_current_registry_version():
    golden = json.loads(GOLDEN_PATH.read_text())

    assert OPERATOR_REGISTRY_VERSION in golden, (
        f"OPERATOR_REGISTRY_VERSION = {OPERATOR_REGISTRY_VERSION} chưa có mục golden. "
        "Vừa bump version? Ghi lại ngữ nghĩa mới bằng lệnh in ở docstring của "
        "regenerate_golden() rồi thêm mục mới vào operator_semantics_golden.json."
    )

    assert current_semantics() == golden[OPERATOR_REGISTRY_VERSION], (
        "Output của operator đã đổi nhưng OPERATOR_REGISTRY_VERSION thì không. "
        "node_id mã hoá cấu trúc chứ không mã hoá ngữ nghĩa, nên artifact cũ sẽ "
        "không bị gate fingerprint (dsl-wiring §3.5) phát hiện là stale. "
        "Hoặc hoàn tác thay đổi, hoặc bump version trong packages/alpha_dsl/registry.py "
        "và thêm mục golden cho version mới."
    )


def test_all_registered_operators_are_guarded():
    golden = json.loads(GOLDEN_PATH.read_text())
    golden_names = set(golden.get(OPERATOR_REGISTRY_VERSION, {}))
    expected = guarded_keys()

    assert UNGUARDED == {}, (
        "UNGUARDED phải rỗng. Nó là cửa thoát hiểm, không phải cấu hình: thêm một "
        "operator vào đó là cách rẻ nhất để làm hàng rào xanh lại sau khi đổi ngữ "
        "nghĩa mà không bump OPERATOR_REGISTRY_VERSION -- đúng thất bại mà hàng rào "
        f"này sinh ra để chặn. Đang có: {sorted(UNGUARDED)}. Nếu thật sự cần một "
        "ngoại lệ, hãy sửa CHÍNH assertion này (để review thấy trong diff), đừng "
        "chỉ thêm một dòng vào dict."
    )

    assert golden_names == expected, (
        "Thiếu độ phủ: golden entries không khớp bề mặt được canh. "
        f"Cần canh nhưng golden thiếu: {sorted(expected - golden_names)}. "
        f"Golden có nhưng không còn được canh: {sorted(golden_names - expected)}. "
        "Chạy lại regenerate_golden()."
    )


def test_boolean_config_alternatives_are_guarded():
    registry = OperatorRegistry()
    declared = {(name, arg, value) for name, ov in CONFIG_VARIANTS for arg, value in ov.items()}
    missing: list[str] = []
    for name in sorted(registry.names()):
        spec = registry.resolve(name)
        for arg_spec in spec.args:
            if arg_spec.value_type != ValueType.CONFIG:
                continue
            if not isinstance(arg_spec.default, bool) or arg_spec.allowed_values is None:
                continue
            for value in arg_spec.allowed_values:
                if value != arg_spec.default and (name, arg_spec.name, value) not in declared:
                    missing.append(f"{name}({arg_spec.name}={value})")

    assert not missing, (
        "Nhánh CONFIG kiểu bool chưa được chụp golden: "
        f"{sorted(missing)}. Thêm mục vào CONFIG_VARIANTS rồi regenerate_golden()."
    )


def test_numeric_fixtures_share_at_least_one_tie_cell():
    primary = sample_matrix().select(SYMBOLS).to_numpy()
    secondary = sample_matrix_secondary().select(SYMBOLS).to_numpy()
    ties = (primary == secondary) & ~np.isnan(primary) & ~np.isnan(secondary)

    assert ties.sum() >= 1, (
        "sample_matrix() và sample_matrix_secondary() không còn ô nào bằng nhau. "
        "Không có ô hoà thì less/less_equal (và greater/greater_equal) "
        "cho kết quả giống hệt nhau và hàng rào không phân biệt được strict với "
        "non-strict. Khôi phục ít nhất một ô trùng giá trị."
    )


def regenerate_golden() -> None:
    golden = json.loads(GOLDEN_PATH.read_text()) if GOLDEN_PATH.exists() else {}
    golden[OPERATOR_REGISTRY_VERSION] = current_semantics()
    GOLDEN_PATH.write_text(json.dumps(golden, indent=2, sort_keys=True) + "\n")
