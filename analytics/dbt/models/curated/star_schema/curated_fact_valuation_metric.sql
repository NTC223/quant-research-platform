{{
    config(
        materialized='incremental',
        incremental_strategy='insert_overwrite',
        partition_by=['months(trade_date)'],
        full_refresh=false,
        on_schema_change='fail',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_valuation_metric',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_ac_valuation_metric') }}
    {% if is_incremental() %}
    where trade_date >= {{ recompute_from() }}
    {% endif %}
),

src_with_cik as (
    select
        s.security_id,
        s.trade_date,
        s.market_cap,
        s.enterprise_value,
        s.vendor_evebit,
        s.vendor_evebitda,
        s.vendor_pe,
        s.vendor_pb,
        s.vendor_ps,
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
        s.market_cap,
        s.enterprise_value,
        s.vendor_evebit,
        s.vendor_evebitda,
        s.vendor_pe,
        s.vendor_pb,
        s.vendor_ps,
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
        market_cap,
        enterprise_value,
        vendor_evebit,
        vendor_evebitda,
        vendor_pe,
        vendor_pb,
        vendor_ps,
        known_from,
        current_timestamp as loaded_at,
        {{ version_chain(['security_id', 'trade_date']) }}
    from resolved
)

select * from final
{% if is_incremental() %}
where trade_date >= {{ recompute_from() }}
{% endif %}
