{% set versioned_models = [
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

with unioned as (
{% for model_name in versioned_models %}
    select '{{ model_name }}' as model, known_from
    from {{ ref(model_name) }}
    {% if not loop.last %}union all{% endif %}
{% endfor %}
)

select model, count(*) as bad_rows
from unioned
where known_from is null
group by model
