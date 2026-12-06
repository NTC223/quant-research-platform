{% set trading_day_models = [
    'std_ac_balance_sheet_statement',
    'std_ac_cash_flow_statement',
    'std_ac_income_statement',
    'std_ac_valuation_metric',
    'std_ac_vendor_financial_metric',
    'std_ar_index_membership',
    'std_ar_listing',
    'std_cm_macro_observation',
    'std_do_financial_report_document',
    'std_ev_cash_dividend',
    'std_ev_delisting_event',
    'std_ev_ipo_event',
    'std_ev_material_event',
    'std_ev_merger_acquisition',
    'std_ev_spinoff',
    'std_ev_stock_split',
    'std_ev_symbol_change_event',
    'std_ip_legal_entity_version',
    'std_pd_share_count_observation',
    'std_pr_institutional_holding_summary',
    'std_tx_alpaca_daily_bar',
    'std_tx_daily_price_bar',
    'std_tx_insider_transaction'
] %}

with all_known_from as (
{% for model_name in trading_day_models %}
    select '{{ model_name }}' as model_name, known_from
    from {{ ref(model_name) }}
    {% if not loop.last %}union all{% endif %}
{% endfor %}
),

violations as (
    select
        a.model_name,
        a.known_from
    from all_known_from a
    left join {{ ref('std_cm_session_calendar') }} s on s.calendar_date = a.known_from
    where a.known_from is not null
      and (s.calendar_date is null or not s.is_session)
)

select * from violations
