{% set default_basket = {
    'column': 'in_top3000',
    'top_n': var('universe_top_n', 3000),
    'exit_rank': var('universe_exit_rank', var('universe_top_n', 3000)),
    'window_days': var('universe_adv_window_days', 63),
    'rebalance': 'daily'
} -%}
{%- set baskets = var('universe_baskets', [default_basket]) -%}
{%- set lead = baskets[0] -%}
{%- set check_baskets = [] -%}
{%- for b in baskets -%}
  {%- if b.window_days == lead.window_days -%}
    {%- do check_baskets.append(b) -%}
  {%- endif -%}
{%- endfor -%}

with trading_days as (
    select date,
           row_number() over (partition by year(date), month(date) order by date) = 1 as is_month_start,
           row_number() over (partition by year(date), quarter(date) order by date) = 1 as is_quarter_start
    from {{ ref('curated_dim_date') }}
    where is_trading_day
),
m as (
    select date, security_id, dollar_volume_rank,
           {%- for b in check_baskets %}
           {{ b.column }},
           lag({{ b.column }}) over (partition by security_id order by date) as was_{{ b.column }}{{ "," if not loop.last }}
           {%- endfor %}
    from {{ ref('curated_universe_membership') }}
)
{% for b in check_baskets %}
select '{{ b.column }}' as basket, m.date, m.security_id, m.dollar_volume_rank
from m
join trading_days t on t.date = m.date
where m.{{ b.column }}
  and not coalesce(m.was_{{ b.column }}, false)
  {%- if b.rebalance == 'monthly' %}
  and t.is_month_start
  {%- elif b.rebalance == 'quarterly' %}
  and t.is_quarter_start
  {%- endif %}
  and m.dollar_volume_rank > {{ b.top_n }}
{{ "union all" if not loop.last }}
{% endfor %}
