{{
    config(
        materialized='incremental',
        incremental_strategy='insert_overwrite',
        partition_by=['months(trade_date)'],
        full_refresh=false,
        on_schema_change='fail',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_daily_price',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_tx_daily_price_bar') }}
    {% if is_incremental() %}
    where trade_date >= {{ recompute_from() }}
    {% endif %}
),

src_with_cik as (
    select
        s.security_id,
        s.trade_date,
        s.raw_open,
        s.raw_high,
        s.raw_low,
        s.raw_close,
        s.raw_volume,
        s.vendor_adjusted_close,
        s.known_from,
        sec.cik
    from src as s
    left join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.security_id
),

resolved as (
    select
        s.security_id,
        {{ listing_key_expr() }} as listing_key,
        {{ company_key_expr() }} as company_key,
        s.trade_date,
        s.raw_open,
        s.raw_high,
        s.raw_low,
        s.raw_close,
        s.raw_volume,
        s.vendor_adjusted_close,
        s.known_from
    from src_with_cik as s
    {{ resolve_security_at('s', 'security_id', 'trade_date') }}
    {{ resolve_company_at('s', 'cik', 'trade_date') }}
),

final as (
    select
        security_id,
        listing_key,
        company_key,
        trade_date,
        raw_open,
        raw_high,
        raw_low,
        raw_close,
        raw_volume,
        vendor_adjusted_close,
        known_from,
        current_timestamp as loaded_at,
        {{ version_chain(['security_id', 'trade_date']) }}
    from resolved
)

select * from final
{% if is_incremental() %}
where trade_date >= {{ recompute_from() }}
{% endif %}
