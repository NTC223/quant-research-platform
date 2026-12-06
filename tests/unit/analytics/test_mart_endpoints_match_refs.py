import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DBT = ROOT / "analytics" / "dbt"
CONFIG = yaml.safe_load((ROOT / "configs" / "curated" / "incremental.yaml").read_text(encoding="utf-8"))

NOT_ENDPOINTS = {"raw_load_log"}

MACRO_DEF = re.compile(r"\{%-?\s*macro\s+(\w+)\s*\(")
REF = re.compile(r"\bref\(\s*'([^']+)'\s*\)")
SOURCE = re.compile(r"\bsource\(\s*'raw'\s*,\s*'([^']+)'\s*\)")
SOURCE_PARAM = re.compile(r"(?<![.\w])source_table\s*=\s*'(raw_\w+)'")
CALL = re.compile(r"\b(\w+)\s*\(")


def _strip_comments(text: str) -> str:
    text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    return "\n".join(line.split("--")[0] for line in text.splitlines())


def _macros() -> dict[str, str]:
    out: dict[str, str] = {}
    for path in (DBT / "macros").glob("*.sql"):
        text = path.read_text(encoding="utf-8")
        starts = [(m.group(1), m.start()) for m in MACRO_DEF.finditer(text)]
        for i, (name, start) in enumerate(starts):
            end = starts[i + 1][1] if i + 1 < len(starts) else len(text)
            out[name] = _strip_comments(text[start:end])
    return out


def _models() -> dict[str, str]:
    return {p.stem: _strip_comments(p.read_text(encoding="utf-8")) for p in (DBT / "models").rglob("*.sql")}


def _raw_endpoint_map() -> dict[str, tuple[str, str]]:
    out = {}
    for path in (ROOT / "contracts" / "raw").glob("*/*.schema.yaml"):
        contract = yaml.safe_load(path.read_text(encoding="utf-8"))
        table = contract["target_table"].split(".")[-1]
        out[table] = (contract["source"], contract["source_endpoint"])
    return out


def _raw_tables_reached(roots: list[str]) -> set[str]:
    models, macros = _models(), _macros()
    seen_models: set[str] = set()
    seen_macros: set[str] = set()
    raw: set[str] = set()
    stack = [("model", r) for r in roots]
    while stack:
        kind, name = stack.pop()
        if kind == "model":
            if name in seen_models or name not in models:
                continue
            seen_models.add(name)
            text = models[name]
        else:
            if name in seen_macros:
                continue
            seen_macros.add(name)
            text = macros[name]
        raw.update(SOURCE.findall(text))
        raw.update(SOURCE_PARAM.findall(text))
        stack.extend(("model", r) for r in REF.findall(text))
        stack.extend(("macro", c) for c in CALL.findall(text) if c in macros)
    return raw


def test_engine_tables_are_the_four_stamped_tables():
    assert set(CONFIG["engine_tables"]) == {
        "curated_fields_price_daily",
        "curated_fields_vwap_daily",
        "curated_fields_fundamental_daily",
        "curated_fields_group_daily",
        "curated_fields_ratios_daily",
        "curated_fields_rolling_daily",
        "curated_macro_daily",
        "curated_universe_membership",
        "curated_dim_date",
    }


def test_mart_endpoints_equal_the_raw_closure_of_engine_tables():
    mapping = _raw_endpoint_map()
    reached = _raw_tables_reached(CONFIG["engine_tables"])
    endpoints = set()
    for table in reached:
        if table in NOT_ENDPOINTS or table.endswith("__unresolved"):
            continue
        assert table in mapping, f"{table}: source raw không có contract -- thêm contract hoặc thêm vào NOT_ENDPOINTS kèm lý do"
        endpoints.add(mapping[table])
    declared = {(e["source"], e["endpoint"]) for e in CONFIG["mart_endpoints"]}
    assert declared == endpoints


def test_spec_list_of_mart_endpoints():
    declared = {(e["source"], e["endpoint"]) for e in CONFIG["mart_endpoints"]}
    assert declared == {
        ("sharadar", "stocks"), ("sharadar", "daily"), ("sharadar", "fundamentals"), ("sharadar", "actions"),
        ("sharadar", "tickers"), ("sharadar", "sp500"), ("sharadar", "funds"), ("alpaca", "daily_bars"), ("fred", "series_observations"),
    }
