{% set monotonic_models = {
    'std_ac_balance_sheet_statement': ['reporting_security_id', 'fiscal_year', 'period'],
    'std_ac_cash_flow_statement': ['reporting_security_id', 'fiscal_year', 'period'],
    'std_ac_income_statement': ['reporting_security_id', 'fiscal_year', 'period'],
    'std_ac_valuation_metric': ['security_id', 'trade_date'],
    'std_ac_vendor_financial_metric': ['reporting_security_id', 'fiscal_year', 'period'],
    'std_ar_index_membership': ['index_symbol', 'security_id', 'valid_from'],
    'std_ar_listing': ['security_id', 'valid_from'],
    'std_cm_macro_observation': ['series_id', 'observation_date'],
    'std_do_financial_report_document': ['reporting_security_id', 'fiscal_year', 'period'],
    'std_ev_cash_dividend': ['security_id', 'ex_dividend_date'],
    'std_ev_delisting_event': ['security_id', 'delisted_date'],
    'std_ev_ipo_event': ['security_id', 'listing_date'],
    'std_ev_material_event': ['cik', 'filing_date', 'event_code'],
    'std_ev_merger_acquisition': ['security_id', 'event_date', 'counterparty_name'],
    'std_ev_spinoff': ['security_id', 'spinoff_date', 'spunoff_symbol'],
    'std_ev_stock_split': ['security_id', 'split_effective_date'],
    'std_ev_symbol_change_event': ['security_id', 'change_date'],
    'std_ip_legal_entity_version': ['cik', 'valid_from'],
    'std_pd_share_count_observation': ['reporting_security_id', 'observation_date'],
    'std_pr_institutional_holding_summary': ['security_id', 'quarter_end_date'],
    'std_tx_alpaca_daily_bar': ['security_id', 'trade_date'],
    'std_tx_daily_price_bar': ['security_id', 'trade_date'],
    'std_tx_insider_transaction': ['security_id', 'filing_date', 'form_type', 'insider_key', 'row_number']
} %}

{% set version_order_cols = {
    'std_ac_balance_sheet_statement': 'known_from',
    'std_ac_cash_flow_statement': 'known_from',
    'std_ac_income_statement': 'known_from',
    'std_ac_vendor_financial_metric': 'known_from',
    'std_do_financial_report_document': 'filing_date',
    'std_pd_share_count_observation': 'filing_date',
    'std_cm_macro_observation': 'vintage_date'
} %}

with
{% for model_name, key_cols in monotonic_models.items() %}
{{ model_name }}_lagged as (
    select
        '{{ model_name }}' as model_name,
        known_from,
        source_run_date,
        lag(known_from) over (
            partition by {{ key_cols | join(', ') }}
            order by source_run_date{% if model_name in version_order_cols %}, {{ version_order_cols[model_name] }}{% endif %}
        ) as prev_known_from
    from {{ ref(model_name) }}
),

{{ model_name }}_descending as (
    select
        model_name,
        known_from,
        prev_known_from,
        source_run_date
    from {{ model_name }}_lagged
    where prev_known_from is not null
      and known_from < prev_known_from
),
{% endfor %}

all_descending as (
{% for model_name in monotonic_models %}
    select * from {{ model_name }}_descending
    {% if not loop.last %}union all{% endif %}
{% endfor %}
)

select * from all_descending
