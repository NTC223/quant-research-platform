import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
MODELS = ROOT / "analytics" / "dbt" / "models" / "standardize"

INFRA_COLS = frozenset({
    "run_date",
    "landing_key",
    "known_from",
    "known_from_basis",
    "pit_basis",
    "source_run_date",
    "source_requested_at",
    "valid_from",
    "next_valid_from",
    "valid_to",
    "is_current",
})

PROBE_MODELS = {
    "std_cm_l2_probe",
    "std_cm_rewrite_floor_probe",
    "std_cm_bvc_probe",
    "std_cm_bvc_probe_system_time",
    "std_cm_bvc_probe_roll",
}

IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def _macro_call(text: str) -> str:
    start = text.index("{{ bitemporal_version_chain(")
    return text[start : text.index(") }}", start)]


def _list_arg(call: str, name: str) -> set[str]:
    match = re.search(rf"{name}=\[(.*?)\]", call, re.S)
    if not match:
        return set()
    return {tok.strip().strip("'\"") for tok in match.group(1).split(",") if tok.strip()}


def _final_select_columns(path: Path, text: str) -> set[str]:
    idx = text.rfind("\nselect\n")
    assert idx != -1, f"{path}: không tìm được select cuối"
    body = text[idx + len("\nselect\n") :]
    end = body.find("\nfrom ")
    assert end != -1, f"{path}: select cuối không có from"
    cols = set()
    for raw in body[:end].split("\n"):
        line = raw.split("--")[0].strip().rstrip(",").strip()
        if not line:
            continue
        if " as " in line:
            line = line.rsplit(" as ", 1)[1].strip()
        if "." in line:
            line = line.rsplit(".", 1)[1].strip()
        assert IDENT.match(line), f"{path}: không parse được cột {line!r}"
        cols.add(line)
    return cols


def _macro_models() -> list[Path]:
    return sorted(
        p
        for p in MODELS.rglob("std_*.sql")
        if p.stem not in PROBE_MODELS and "bitemporal_version_chain(" in p.read_text(encoding="utf-8")
    )


def test_survey_still_covers_thirty_models() -> None:
    assert len(_macro_models()) == 10


def test_every_exposed_column_is_accounted_for() -> None:
    failures = []
    for path in _macro_models():
        text = path.read_text(encoding="utf-8")
        call = _macro_call(text)
        accounted = (
            _list_arg(call, "key_cols")
            | _list_arg(call, "fingerprint_cols")
            | _list_arg(call, "fingerprint_excluded_cols")
            | INFRA_COLS
        )
        orphans = sorted(_final_select_columns(path, text) - accounted)
        if orphans:
            failures.append(f"{path.relative_to(ROOT)}: {orphans}")
    assert not failures, "Cột phơi mà không được kết toán:\n" + "\n".join(failures)


def test_detector_goes_red_when_a_column_is_dropped_from_fingerprint() -> None:
    path = MODELS / "event" / "std_ev_stock_split.sql"
    text = path.read_text(encoding="utf-8")
    sabotaged = text.replace("'numerator',", "", 1)
    call = _macro_call(sabotaged)
    accounted = (
        _list_arg(call, "key_cols")
        | _list_arg(call, "fingerprint_cols")
        | _list_arg(call, "fingerprint_excluded_cols")
        | INFRA_COLS
    )
    assert "numerator" in _final_select_columns(path, sabotaged) - accounted


SYSTEM_TIME_MODELS: frozenset[str] = frozenset()


def test_every_macro_model_exposes_known_from_basis() -> None:
    missing = [
        str(p.relative_to(ROOT))
        for p in _macro_models()
        if "known_from_basis" not in _final_select_columns(p, p.read_text(encoding="utf-8"))
    ]
    assert not missing, "Thiếu known_from_basis ở select cuối:\n" + "\n".join(missing)


def test_run_date_anchored_models_declare_system_time() -> None:
    anchors_run_date = re.compile(r"first_known_from_expr\s*=\s*'run_date'")
    declares_system_time = re.compile(r"first_known_from_is_system_time\s*=\s*true")
    for path in _macro_models():
        text = path.read_text(encoding="utf-8")
        call = _macro_call(text)
        expects = path.stem in SYSTEM_TIME_MODELS
        assert bool(anchors_run_date.search(call)) == expects, path.stem
        assert bool(declares_system_time.search(call)) == expects, path.stem


def test_known_from_basis_documented_and_constrained() -> None:
    root = Path(__file__).resolve().parents[3]
    models_dir = root / "analytics" / "dbt" / "models" / "standardize"
    BASE_VALUES = ["business_date", "system_time"]
    ASSUMED_LABELS = {"assumed_since_ipo", "assumed_filing_lag"}
    label_pattern = re.compile(r"first_known_from_basis_label\s*=\s*'([a-z_]+)'")

    sql_with_col = {
        p.stem
        for p in models_dir.rglob("std_*.sql")
        if p.stem not in PROBE_MODELS
        and (
            re.search(
                r"\bknown_from_basis\b(?!\s+as\s+(?!known_from_basis\b))",
                p.read_text(encoding="utf-8"),
            )
            or "std_simple_model(" in p.read_text(encoding="utf-8")
            or "std_fundamentals_model(" in p.read_text(encoding="utf-8")
        )
    }
    expected_values = {}
    for p in models_dir.rglob("std_*.sql"):
        if p.stem not in sql_with_col:
            continue
        match = label_pattern.search(p.read_text(encoding="utf-8"))
        if match is None:
            expected_values[p.stem] = sorted(BASE_VALUES)
            continue
        label = match.group(1)
        assert label in ASSUMED_LABELS, (
            f"{p.stem}: first_known_from_basis_label='{label}' không nằm trong "
            f"4 giá trị known_from_basis đã khai ở AGENTS.md {sorted(ASSUMED_LABELS)}"
        )
        expected_values[p.stem] = sorted(BASE_VALUES + [label])

    EVENT_DATED = {
        "std_ar_listing": ["assumed_since_ipo", "business_date"],
        "std_ar_index_membership": ["assumed_since_ipo", "business_date"],
        "std_cm_macro_observation": ["assumed_filing_lag", "business_date"],
        "std_tx_alpaca_daily_bar": ["business_date", "system_time"],
    }
    for name, values in EVENT_DATED.items():
        assert name in sql_with_col, f"{name}: khai EVENT_DATED nhưng SQL không có known_from_basis"
        expected_values[name] = values

    documented = {}
    for schema in models_dir.rglob("schema.yml"):
        doc = yaml.safe_load(schema.read_text(encoding="utf-8")) or {}
        for model in doc.get("models") or []:
            for col in model.get("columns") or []:
                if col.get("name") != "known_from_basis":
                    continue
                assert "tests" not in col, f"{model['name']}: dùng `tests:`, tầng này dùng `data_tests:`"
                values = [
                    t["accepted_values"]["values"]
                    for t in col.get("data_tests") or []
                    if isinstance(t, dict) and "accepted_values" in t
                ]
                documented[model["name"]] = (col.get("description"), values)
    missing = sorted(sql_with_col - documented.keys())
    assert not missing, "known_from_basis chưa khai trong schema.yml:\n" + "\n".join(missing)
    extra = sorted(documented.keys() - sql_with_col)
    assert not extra, "known_from_basis khai trong schema.yml nhưng SQL không có cột:\n" + "\n".join(extra)
    for name, (description, values) in sorted(documented.items()):
        assert description, f"{name}: thiếu description"
        assert len(values) == 1, f"{name}: phải có đúng 1 khối accepted_values, có {len(values)}"
        assert sorted(values[0]) == expected_values[name], (
            f"{name}: accepted_values {sorted(values[0])} không khớp nhãn SQL thực dùng "
            f"{expected_values[name]}"
        )


MACROS = ROOT / "analytics" / "dbt" / "macros"

SOURCE_DATED = {
    "std_ar_listing": "sự kiện đổi mã / đổi sàn có ngày thật trong actions",
    "std_ar_index_membership": "sự kiện added / removed có ngày thật trong sp500",
    "std_cm_macro_observation": "vintage của FRED mang ngày công bố thật",
    "std_tx_alpaca_daily_bar": "bar Alpaca SCD2 mang ngày giao dịch thật (trade_date)",
}
RESOLVER_COLUMNS = {"security_id", "cik"}


def _versioned_models() -> dict[str, Path]:
    declared = set()
    for schema in MODELS.rglob("schema.yml"):
        doc = yaml.safe_load(schema.read_text(encoding="utf-8")) or {}
        for model in doc.get("models") or []:
            if any(col.get("name") == "known_from" for col in model.get("columns") or []):
                declared.add(model["name"])
    return {p.stem: p for p in MODELS.rglob("std_*.sql") if p.stem in declared}


def _routes(name: str, text: str) -> list[str]:
    routes = []
    if "bitemporal_version_chain(" in text:
        routes.append("direct")
    if "std_simple_model(" in text:
        routes.append("simple")
    if "std_fundamentals_model(" in text:
        routes.append("fundamentals")
    if name in SOURCE_DATED:
        routes.append("source_dated")
    return routes


def test_every_versioned_model_takes_exactly_one_route() -> None:
    failures = []
    for name, path in sorted(_versioned_models().items()):
        routes = _routes(name, path.read_text(encoding="utf-8"))
        if len(routes) != 1:
            failures.append(f"{name}: {routes or 'không thuộc đường nào'}")
    assert not failures, "Model có known_from phải thuộc đúng một đường:\n" + "\n".join(failures)


def test_every_model_producing_known_from_declares_it_in_schema() -> None:
    probe_models = PROBE_MODELS
    producing = set()
    jinja_comments = re.compile(r"\{#.*?#\}", re.S)
    for path in MODELS.rglob("std_*.sql"):
        if path.stem in probe_models:
            continue
        text = path.read_text(encoding="utf-8")
        no_jinja = jinja_comments.sub("", text)
        clean_lines = [
            line for line in no_jinja.splitlines()
            if not line.strip().startswith("--")
        ]
        clean_text = "\n".join(clean_lines)
        if re.search(r"\bknown_from\b", clean_text) or _routes(path.stem, text):
            producing.add(path.stem)
    versioned = set(_versioned_models())
    missing = sorted(producing - versioned)
    assert not missing, (
        f"Model sinh known_from nhưng chưa khai trong schema.yml: {missing}"
    )


def test_route_census() -> None:
    census: dict[str, int] = {}
    for name, path in _versioned_models().items():
        for route in _routes(name, path.read_text(encoding="utf-8")):
            census[route] = census.get(route, 0) + 1
    assert census == {"direct": 10, "simple": 4, "fundamentals": 5, "source_dated": 4}


def test_source_dated_exemptions_still_exist_and_carry_a_reason() -> None:
    models = _versioned_models()
    for name, reason in SOURCE_DATED.items():
        assert name in models, f"{name}: khai SOURCE_DATED nhưng không còn là model có known_from"
        assert reason.strip()


def test_indirect_routes_fingerprint_everything_they_expose() -> None:
    simple = (MACROS / "std_simple_model.sql").read_text(encoding="utf-8")
    assert "fingerprint_cols=_ssm_fingerprint" in simple
    tail = simple[simple.rindex("\nselect\n") :]
    assert "{%- for name in key_cols %}" in tail
    assert "{%- for name in _ssm_fingerprint %}" in tail
    for line in tail.split("\n"):
        stripped = line.strip().rstrip(",")
        if not stripped or stripped.startswith(("{%", "{{", "select", "from")):
            continue
        assert stripped in {"source_run_date", "known_from", "known_from_basis", "pit_basis"}, stripped

    fundamentals = (MACROS / "std_fundamentals_model.sql").read_text(encoding="utf-8")
    assert "fingerprint_cols=_sfm_fingerprint" in fundamentals


def test_simple_models_select_every_key_column_they_declare() -> None:
    for name, path in sorted(_versioned_models().items()):
        text = path.read_text(encoding="utf-8")
        if "std_simple_model(" not in text:
            continue
        call = text[text.index("std_simple_model(") :]
        key_cols = _list_arg(call, "key_cols")
        columns_block = re.search(r"columns=\{(.*?)\n    \}", call, re.S)
        assert columns_block, f"{name}: không đọc được khối columns"
        declared = set(re.findall(r"^\s*'([a-z_0-9]+)'\s*:", columns_block.group(1), re.M))
        missing = sorted(key_cols - declared - RESOLVER_COLUMNS)
        assert not missing, f"{name}: key_cols không có trong columns: {missing}"


