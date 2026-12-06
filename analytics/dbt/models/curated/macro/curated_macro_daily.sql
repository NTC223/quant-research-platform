{% set lookback_rows = 0 %}
{% set lookback_sessions = 0 %}
{{
    config(
        materialized='incremental',
        full_refresh=false,
        incremental_strategy='insert_overwrite',
        partition_by=['months(date)'],
        on_schema_change='fail',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_macro_daily',
        tags=['layer::curated', 'engine_table'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=[]
    )
}}

{% set macro_fields = [
    ('DFF', 'fed_funds_rate'),
    ('SOFR', 'sofr'),
    ('CPIAUCSL', 'us_cpi_all'),
    ('CPILFESL', 'us_cpi_core'),
    ('PCEPI', 'us_pce'),
    ('PCEPILFE', 'us_pce_core'),
    ('PPIACO', 'us_ppi'),
    ('GDP', 'us_gdp_nominal'),
    ('A191RL1Q225SBEA', 'us_gdp_real_growth'),
    ('UNRATE', 'us_unemployment'),
    ('PAYEMS', 'us_nonfarm_payroll'),
    ('ICSA', 'us_initial_claims'),
    ('RSAFS', 'us_retail_sales'),
    ('DGS1MO', 'yield_1m'),
    ('DGS3MO', 'yield_3m'),
    ('DGS2', 'yield_2y'),
    ('DGS5', 'yield_5y'),
    ('DGS10', 'yield_10y'),
    ('DGS30', 'yield_30y'),
    ('BAMLH0A0HYM2', 'credit_spread_hy'),
    ('BAMLC0A0CM', 'credit_spread_ig'),
    ('VIXCLS', 'vix'),
    ('SP500', 'sp500_index'),
    ('DTWEXBGS', 'dollar_index_dxy')
] %}

with spine as (
    select date from {{ ref('curated_dim_date') }}
),

observations as (
    {{ collapse_asof(
        source_rel=ref('std_cm_macro_observation'),
        key_cols=['series_id'],
        spine_rel=ref('curated_dim_date'),
        shape='A',
        max_staleness_days=90,
        period_col='observation_date'
    ) }}
),

final as (
    select
        s.date,
        {%- for series_id, column_name in macro_fields %}
        max(case when o.series_id = '{{ series_id }}' then o.observation_value end) as {{ column_name }},
        {%- endfor %}
        current_timestamp as loaded_at
    from spine s
    left join observations o on o.date = s.date
    group by s.date
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
