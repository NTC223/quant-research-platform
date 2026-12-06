{% set baskets = var('universe_baskets', none) %}
{% set adv_window = baskets[0]['window_days'] if baskets else (var('universe_adv_window_days', 63) if var is defined else 63) %}
{% set lookback_rows = 1 %}
{% set lookback_sessions = (baskets | map(attribute='window_days') | max if baskets else adv_window) - 1 %}
{{
    config(
        materialized='incremental',
        full_refresh=false,
        incremental_strategy='insert_overwrite',
        partition_by=['months(date)'],
        on_schema_change='fail',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_universe_membership',
        tags=['layer::curated', 'engine_table'],
        lookback_rows=lookback_rows,
        lookback_sessions=lookback_sessions,
        state_columns=['in_top3000', 'in_top2000', 'in_top1000', 'in_top500', 'in_top200', 'in_topsp500']
    )
}}

with membership_topn as (
{{ universe_membership_body(
    price_rel=ref('__fam_price'),
    dim_date_rel=ref('curated_dim_date'),
    security_rel=ref('std_pd_security'),
    candidate_rel=ref('__universe_candidate_interval'),
    window_days=adv_window,
    top_n=var('universe_top_n', 3000),
    valuation_rel=ref('std_ac_valuation_metric'),
    min_price=var('universe_min_price', 0),
    min_market_cap=var('universe_min_market_cap', 0),
    exit_rank=var('universe_exit_rank', none),
    recompute_from=recompute_from(),
    lookback_sessions=lookback_sessions,
    lookback_rows=lookback_rows,
    state_rel=this if is_incremental() else none,
    baskets=baskets
) }}
),

{{ sp500_membership_flag(
    index_rel=ref('std_ar_index_membership'),
    sessions_cte='membership_topn',
    sp500_cfg=var('universe_sp500', none)
) }},

final as (
    select
        m.date,
        m.security_id,
        m.dollar_volume_rank,
        {%- if baskets %}
        {%- for b in baskets %}
        m.{{ b.column }},
        {%- endfor %}
        {%- else %}
        m.in_top3000,
        {%- endif %}
        coalesce(sp.in_topsp500, false) as in_topsp500,
        m.loaded_at
    from membership_topn m
    left join sp500_membership sp
      on sp.date = m.date
     and sp.security_id = m.security_id
)

select * from final
{% if is_incremental() %}
where date >= {{ recompute_from() }}
{% endif %}
