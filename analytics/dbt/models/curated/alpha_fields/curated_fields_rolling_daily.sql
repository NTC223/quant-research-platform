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
        alias='curated_fields_rolling_daily',
        tags=['layer::curated', 'engine_table'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=[]
    )
}}

with final as (
select
    s.date,
    s.security_id,
    r.historical_volatility_10,
    r.historical_volatility_20,
    r.historical_volatility_30,
    r.historical_volatility_60,
    r.historical_volatility_90,
    r.historical_volatility_120,
    r.historical_volatility_150,
    r.historical_volatility_180,
    r.parkinson_volatility_10,
    r.parkinson_volatility_20,
    r.parkinson_volatility_30,
    r.parkinson_volatility_60,
    r.parkinson_volatility_90,
    r.parkinson_volatility_120,
    r.parkinson_volatility_150,
    r.parkinson_volatility_180,
    r.beta_last_30_days_spy,
    r.beta_last_60_days_spy,
    r.beta_last_90_days_spy,
    r.beta_last_360_days_spy,
    r.correlation_last_30_days_spy,
    r.correlation_last_60_days_spy,
    r.correlation_last_360_days_spy,
    r.systematic_risk_last_60_days,
    r.systematic_risk_last_90_days,
    r.systematic_risk_last_360_days,
    r.unsystematic_risk_last_30_days,
    r.unsystematic_risk_last_60_days,
    r.unsystematic_risk_last_90_days,
    r.unsystematic_risk_last_360_days,
    r.atr14,
    r.atr_ratio,
    r.adv30,
    r.volume_sum_252,
    r.adjustment_factor_daily,
    current_timestamp as loaded_at
from {{ ref('__spine_daily') }} s
left join {{ ref('__fam_rolling') }}     r on r.date = s.date and r.security_id = s.security_id
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
