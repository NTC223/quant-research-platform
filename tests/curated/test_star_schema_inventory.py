from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml

STAR_SCHEMA_DIR = Path("analytics/dbt/models/curated/star_schema")
SCHEMA_YML = STAR_SCHEMA_DIR / "schema.yml"

SOURCE_OF = {
    "curated_dim_country": ("std_lo_country", "country_code"),
    "curated_dim_currency": ("std_cm_currency", "currency_code"),
    "curated_dim_exchange": ("std_lo_exchange_venue", "exchange_code"),
    "curated_dim_sic_code": ("std_cm_industry_classification_system", "sic_code"),
    "curated_dim_market_index": ("std_pd_market_index", "index_symbol"),
    "curated_dim_macro_series": ("std_cm_macro_series", "series_id"),
    "curated_dim_insider_transaction_type": ("std_tx_insider_transaction_type", "transaction_code"),
    "curated_dim_sector": ("std_gr_sector", "sector_key"),
    "curated_dim_industry": ("std_gr_industry", "industry_key"),
    "curated_dim_corporate_insider": ("std_ip_corporate_insider", "insider_key"),
    "curated_dim_material_event_item": None,
    "curated_dim_security": ("std_pd_security", "security_id"),
    "curated_dim_security_identifier": (
        "std_pd_security_identifier",
        "(security_id, scheme, identifier_value, valid_from)",
    ),
    "curated_dim_listing": (
        "std_ar_listing",
        "(security_id, valid_from, known_from)",
    ),
    "curated_dim_company": (
        "std_ip_legal_entity_version",
        "(cik, valid_from, known_from)",
    ),
    "curated_dim_financial_report_document": (
        "std_do_financial_report_document",
        "(reporting_security_id, fiscal_year, period, known_from)",
    ),
    "curated_bridge_index_membership": (
        "std_ar_index_membership",
        "(index_symbol, security_id, valid_from, known_from)",
    ),
    "curated_fact_daily_price": (
        "std_tx_daily_price_bar",
        "(security_id, trade_date, known_from)",
    ),
    "curated_fact_alpaca_daily_bar": (
        "std_tx_alpaca_daily_bar",
        "(security_id, trade_date, known_from)",
    ),
    "curated_fact_valuation_metric": (
        "std_ac_valuation_metric",
        "(security_id, trade_date, known_from)",
    ),
    "curated_fact_income_statement": (
        "std_ac_income_statement",
        "(reporting_security_id, fiscal_year, period, known_from)",
    ),
    "curated_fact_balance_sheet": (
        "std_ac_balance_sheet_statement",
        "(reporting_security_id, fiscal_year, period, known_from)",
    ),
    "curated_fact_cash_flow": (
        "std_ac_cash_flow_statement",
        "(reporting_security_id, fiscal_year, period, known_from)",
    ),
    "curated_fact_vendor_financial_metric": (
        "std_ac_vendor_financial_metric",
        "(reporting_security_id, fiscal_year, period, known_from)",
    ),
    "curated_fact_cash_dividend": (
        "std_ev_cash_dividend",
        "(security_id, ex_dividend_date, known_from)",
    ),
    "curated_fact_stock_split": (
        "std_ev_stock_split",
        "(security_id, split_effective_date, known_from)",
    ),
    "curated_fact_share_count": (
        "std_pd_share_count_observation",
        "(reporting_security_id, observation_date, known_from)",
    ),
    "curated_fact_delisting": (
        "std_ev_delisting_event",
        "(security_id, delisted_date, known_from)",
    ),
    "curated_fact_macro_observation": (
        "std_cm_macro_observation",
        "(series_id, observation_date, known_from)",
    ),
    "curated_fact_earnings_announcement": None,
    "curated_fact_insider_transaction": (
        "std_tx_insider_transaction",
        "(security_id, filing_date, form_type, insider_key, row_number, known_from)",
    ),
    "curated_fact_ipo_event": (
        "std_ev_ipo_event",
        "(security_id, listing_date, known_from)",
    ),
    "curated_fact_merger_acquisition": (
        "std_ev_merger_acquisition",
        "(security_id, event_date, counterparty_name, known_from)",
    ),
    "curated_fact_symbol_change": (
        "std_ev_symbol_change_event",
        "(security_id, change_date, known_from)",
    ),
    "curated_fact_spinoff": (
        "std_ev_spinoff",
        "(security_id, spinoff_date, spunoff_symbol, known_from)",
    ),
    "curated_fact_material_event": (
        "std_ev_material_event",
        "(cik, filing_date, event_code, known_from)",
    ),
    "curated_fact_institutional_holding_summary": (
        "std_pr_institutional_holding_summary",
        "(security_id, quarter_end_date, known_from)",
    ),
}

def _query_trino(sql: str) -> list[list[str | None]]:
    cmd = [
        "docker", "compose", "--env-file", ".env",
        "-f", "infra/docker-compose.yml", "exec", "-T", "trino",
        "trino", "--server", "localhost:8080", "--catalog", "lakehouse",
        "--output-format", "TSV", "--execute", sql,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    rows = []
    for line in res.stdout.splitlines():
        parts = line.split("\t")
        rows.append([p if p != "NULL" and p != "" else None for p in parts])
    return rows


_query_trino_rows = _query_trino


def _hash_batch_predicate(col: str, batch_idx: int, n_batches: int = 16) -> str:
    expr = f"mod(abs(from_big_endian_64(xxhash64(to_utf8(cast({col} as varchar))))), {n_batches}) = {batch_idx}"
    if batch_idx == 0:
        return f"({expr} or {col} is null)"
    return expr


def _get_parity_counts(model: str, source: str, key: str, n_batches: int = 16) -> tuple[int, int, int]:
    curated_n = _row_count(model)
    if curated_n < 1_000_000:
        rows = _query_trino(
            f"select (select count(*) from lakehouse.curated.{model}),"
            f" (select count(*) from lakehouse.standardize.{source}),"
            f" (select count(distinct {key}) from lakehouse.standardize.{source})"
        )
        return int(rows[0][0]), int(rows[0][1]), int(rows[0][2])

    if key.startswith("(") and key.endswith(")"):
        first_key = key[1:-1].split(",")[0].strip()
    else:
        first_key = key.strip()

    total_curated = 0
    total_src = 0
    total_keys = 0
    for i in range(n_batches):
        pred = _hash_batch_predicate(first_key, i, n_batches)
        rows = _query_trino(
            f"select (select count(*) from lakehouse.curated.{model} where {pred}),"
            f" (select count(*) from lakehouse.standardize.{source} where {pred}),"
            f" (select count(distinct {key}) from lakehouse.standardize.{source} where {pred})"
        )
        total_curated += int(rows[0][0])
        total_src += int(rows[0][1])
        total_keys += int(rows[0][2])

    assert total_curated == curated_n, (
        f"{model}: tổng số dòng cộng từ các lô ({total_curated}) không khớp count(*) của cả bảng ({curated_n})"
    )
    src_n = int(_query_trino(f"select count(*) from lakehouse.standardize.{source}")[0][0])
    assert total_src == src_n, (
        f"{source}: tổng số dòng cộng từ các lô ({total_src}) không khớp count(*) của cả bảng ({src_n})"
    )
    return total_curated, total_src, total_keys


def _discover_models() -> list[str]:
    return sorted(p.stem for p in STAR_SCHEMA_DIR.glob("*.sql"))


def _pending_flags() -> dict[str, bool]:
    flags = {}
    for p in STAR_SCHEMA_DIR.glob("schema*.yml"):
        doc = yaml.safe_load(p.read_text(encoding="utf-8"))
        for model in doc.get("models", []):
            meta = model.get("meta") or {}
            flags[model["name"]] = bool(meta.get("pending_data", False))
    return flags


def _row_count(table: str) -> int:
    rows = _query_trino(f"select count(*) from lakehouse.curated.{table}")
    return int(rows[0][0])


@pytest.fixture(scope="module")
def models() -> list[str]:
    found = _discover_models()
    assert found, f"Không tìm thấy model nào trong {STAR_SCHEMA_DIR} -- test này sẽ vô nghĩa"
    return found


def test_every_model_is_declared_in_schema_yml(models: list[str]) -> None:
    declared = set(_pending_flags())
    missing = sorted(set(models) - declared)
    assert not missing, f"Model thiếu khai báo trong schema.yml: {missing}"


def test_no_model_is_empty_without_a_declared_reason(models: list[str]) -> None:
    flags = _pending_flags()
    violations = []
    for model in models:
        n = _row_count(model)
        pending = flags.get(model, False)
        if pending and n > 0:
            violations.append(
                f"{model}: mang pending_data nhưng đã có {n} dòng -- dữ liệu đã về, "
                f"gỡ cờ, bổ sung test thật, và xem nợ N-1..N-4 trong spec §6"
            )
        if not pending and n == 0:
            violations.append(
                f"{model}: không mang pending_data nhưng đang 0 dòng -- pipeline hỏng"
            )
    assert not violations, "\n".join(violations)


def test_every_model_matches_its_source_row_count(models: list[str]) -> None:
    violations = []
    for model in models:
        assert model in SOURCE_OF, f"{model} chưa khai nguồn trong SOURCE_OF"
        if SOURCE_OF[model] is None:
            continue
        source, key = SOURCE_OF[model]
        curated_rows, src_rows, src_keys = _get_parity_counts(model, source, key)
        if curated_rows != src_rows or curated_rows != src_keys:
            violations.append(
                f"{model}: {curated_rows} dòng, nhưng nguồn {source} có {src_rows} dòng "
                f"và {src_keys} khoá phân biệt"
            )
    assert not violations, "\n".join(violations)


def test_fact_rows_keep_one_security_id_across_a_symbol_change():
    rows = _query_trino(
        "with span as ("
        "  select security_id, min(trade_date) as first_date, max(trade_date) as last_date "
        "  from lakehouse.curated.curated_fact_valuation_metric group by security_id"
        ") "
        "select c.security_id, c.change_date, c.old_symbol, c.new_symbol "
        "from lakehouse.curated.curated_fact_symbol_change c "
        "join span s on s.security_id = c.security_id "
        "where c.is_current and c.old_symbol <> c.new_symbol "
        "  and s.first_date < c.change_date and s.last_date >= c.change_date "
        "order by c.change_date desc limit 1;"
    )
    assert rows, "không có ca đổi mã nào có giá ở cả hai phía"
    sid, change_date = rows[0][0], rows[0][1]
    labels = _query_trino(
        "select count(distinct l.symbol), count(distinct f.security_id) "
        "from lakehouse.curated.curated_fact_valuation_metric f "
        "join lakehouse.curated.curated_dim_listing l on l.listing_key = f.listing_key "
        f"where f.security_id = '{sid}' and l.symbol is not null "
        f"and f.trade_date between date '{change_date}' - interval '30' day and date '{change_date}' + interval '30' day;"
    )
    assert int(labels[0][1]) == 1
    assert int(labels[0][0]) >= 2, (sid, change_date, labels)


def test_unresolved_listing_rows_are_kept_not_dropped():
    rows = _query_trino(
        "select (select count(*) from lakehouse.curated.curated_fact_insider_transaction), "
        "(select count(*) from lakehouse.standardize.std_tx_insider_transaction), "
        "(select count(*) from lakehouse.curated.curated_fact_insider_transaction where listing_key is null);"
    )
    assert int(rows[0][0]) == int(rows[0][1])
    assert int(rows[0][2]) >= 0
