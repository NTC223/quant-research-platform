{% macro universe_membership_body(price_rel, dim_date_rel, security_rel, candidate_rel, window_days, top_n, include_adv_debug_columns=false, valuation_rel=none, min_price=0, min_market_cap=0, exit_rank=none, recompute_from=none, lookback_sessions=0, lookback_rows=0, state_rel=none, baskets=none) %}

{%- set use_price_floor = (min_price | float) > 0 -%}
{%- set use_cap_floor = (min_market_cap | float) > 0 and valuation_rel is not none -%}
{%- set exit_rank = top_n if exit_rank is none else exit_rank -%}
{%- set baskets = baskets if baskets is not none else [
      {'column': 'in_top3000', 'top_n': top_n, 'exit_rank': exit_rank, 'window_days': window_days, 'rebalance': 'daily'}] -%}
{%- set windows = baskets | map(attribute='window_days') | unique | list -%}
{%- set lead = baskets[0] -%}

with trading_days as (
    select date,
           row_number() over (order by date) as trading_day_no,
           row_number() over (partition by year(date), month(date) order by date) = 1 as is_month_start,
           row_number() over (partition by year(date), quarter(date) order by date) = 1 as is_quarter_start
    from {{ dim_date_rel }}
    where is_trading_day
),

sessions_all as (
    select p.security_id, p.date, p.dollar_volume,
           {%- if use_price_floor %}
           p.raw_close as close,
           {%- endif %}
           {%- if use_cap_floor %}
           v.market_cap,
           {%- endif %}
           t.trading_day_no,
           t.is_month_start,
           t.is_quarter_start
    from {{ price_rel }} p
    join trading_days t on t.date = p.date
    join {{ security_rel }} c
      on c.security_id = p.security_id
    {%- if use_cap_floor %}
    left join (
        select security_id, trade_date, min_by(market_cap, known_from) as market_cap
        from {{ valuation_rel }}
        group by security_id, trade_date
    ) v on v.security_id = p.security_id and v.trade_date = p.date
    {%- endif %}
),

{%- if recompute_from is not none %}
first_window_session as (
    select min(trading_day_no) as first_no
    from trading_days
    where date >= {{ recompute_from }}
),

sessions_before_ranked as (
    select s.*, row_number() over (partition by s.security_id order by s.trading_day_no desc) as __lookback_rn
    from sessions_all s
    where s.date < {{ recompute_from }}
),

sessions as (
    select s.*
    from sessions_all s
    join first_window_session f on s.trading_day_no >= f.first_no - {{ lookback_sessions }}
    union all
    select b.security_id, b.date, b.dollar_volume,
           {%- if use_price_floor %} b.close,{% endif %}
           {%- if use_cap_floor %} b.market_cap,{% endif %}
           b.trading_day_no,
           b.is_month_start,
           b.is_quarter_start
    from sessions_before_ranked b
    join first_window_session f on b.trading_day_no < f.first_no - {{ lookback_sessions }}
    where b.__lookback_rn <= {{ lookback_rows }}
),

membership_state_ranked as (
    select security_id,
           date as state_date,
           {%- for b in baskets %}
           {{ b.column }},
           {%- endfor %}
           row_number() over (partition by security_id order by date desc) as __state_rn
    from {{ state_rel }}
    where date < {{ recompute_from }}
),

membership_state as (
    select security_id,
           state_date,
           {%- for b in baskets %}
           {{ b.column }} as __state_{{ b.column }},
           {%- endfor %}
           1 as __dummy
    from membership_state_ranked
    where __state_rn = 1
),
{%- else %}
sessions as (
    select * from sessions_all
),
{%- endif %}

adv as (
    select security_id, date, trading_day_no, is_month_start, is_quarter_start,
           {%- if use_price_floor %}
           lag(close) over (partition by security_id order by trading_day_no) as prev_close,
           {%- endif %}
           {%- if use_cap_floor %}
           lag(market_cap) over (partition by security_id order by trading_day_no) as prev_market_cap,
           {%- endif %}
           {%- for w in windows %}
           avg(dollar_volume) over (
               partition by security_id order by trading_day_no
               range between {{ w - 1 }} preceding and current row) as adv_w{{ w }},
           {%- endfor %}
           count(dollar_volume) over (
               partition by security_id order by trading_day_no
               range between {{ lead.window_days - 1 }} preceding and current row) as adv_sessions
    from sessions
),

masked as (
    select
        a.*,
        c.candidate_from
    from adv a
    join {{ candidate_rel }} c
      on c.security_id = a.security_id
     and a.date >= c.candidate_from
     and (c.candidate_to is null or a.date < c.candidate_to)
),

eligible as (
    select *,
        (
            {% if use_price_floor %}coalesce(prev_close >= {{ min_price }}, false){% else %}true{% endif %}
            and
            {% if use_cap_floor %}coalesce(prev_market_cap >= {{ min_market_cap }}, true){% else %}true{% endif %}
        ) as is_eligible
    from masked
),

ranked as (
    select
        date, security_id, candidate_from, adv_sessions, is_eligible, is_month_start, is_quarter_start,
        adv_w{{ lead.window_days }} as adv_63,
        {%- for w in windows %}
        row_number() over (
            partition by date
            order by is_eligible desc, adv_w{{ w }} desc, security_id asc
        ) as rank_w{{ w }},
        {%- endfor %}
        row_number() over (
            partition by date
            order by is_eligible desc, adv_w{{ lead.window_days }} desc, security_id asc
        ) as dollar_volume_rank
    from eligible
),

flagged as (
    select *,
        {%- for b in baskets %}
        case
            {%- if b.rebalance == 'monthly' %} when not is_month_start then null
            {%- elif b.rebalance == 'quarterly' %} when not is_quarter_start then null{% endif %}
            when not is_eligible or rank_w{{ b.window_days }} > {{ b.exit_rank }} then false
            when rank_w{{ b.window_days }} <= {{ b.top_n }} then true
        end as __event_{{ b.column }}{{ "," if not loop.last }}
        {%- endfor %}
    from ranked
)

select
    f.date,
    f.security_id,
    f.dollar_volume_rank,
    {%- for b in baskets %}
    coalesce(
        last({% if recompute_from is not none %}case when f.date >= {{ recompute_from }} then f.__event_{{ b.column }} end{% else %}f.__event_{{ b.column }}{% endif %}, true) over (
            partition by f.security_id, f.candidate_from order by f.date
            rows between unbounded preceding and current row),
        {% if recompute_from is not none %}case when st.state_date >= f.candidate_from then st.__state_{{ b.column }} else false end,{% endif %}
        false
    ) as {{ b.column }},
    {%- endfor %}
    {%- if include_adv_debug_columns %}
    f.adv_63,
    {%- endif %}
    current_timestamp as loaded_at
from flagged f
{% if recompute_from is not none %}left join membership_state st on st.security_id = f.security_id{% endif %}

{% endmacro %}
