{%- set default_basket = {
    'column': 'in_top3000',
    'top_n': var('universe_top_n', 3000),
    'exit_rank': var('universe_exit_rank', var('universe_top_n', 3000)),
    'window_days': var('universe_adv_window_days', 63),
    'rebalance': 'daily'
} -%}
{%- set baskets = var('universe_baskets', [default_basket]) -%}

{% for b in baskets %}
select '{{ b.column }}' as basket, date, count(*) as member_count
from {{ ref('curated_universe_membership') }}
where {{ b.column }}
group by date
having count(*) > {{ b.exit_rank }}
{{ "union all" if not loop.last }}
{% endfor %}
