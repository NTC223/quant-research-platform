{% macro fam_price_body(bars_rel, split_rel, dividend_rel, spinoff_rel, next_trading_day_rel, recompute_from=none, lookback_rows=0, state_rel=none) %}

with bars_versioned as (
    select
        security_id,
        trade_date as date,
        raw_open,
        raw_high,
        raw_low,
        raw_close,
        raw_volume,
        row_number() over (
            partition by security_id, trade_date
            order by known_from desc, source_run_date desc
        ) as __bar_rn
    from {{ bars_rel }}
),

bars as (
    select security_id, date, raw_open, raw_high, raw_low, raw_close, raw_volume
    from bars_versioned
    where __bar_rn = 1
),

{%- if recompute_from is not none %}
bars_before_ranked as (
    select b.*,
           row_number() over (partition by b.security_id order by b.date desc) as __lookback_rn
    from bars b
    where b.date < {{ recompute_from }}
),

bars_read as (
    select security_id, date, raw_open, raw_high, raw_low, raw_close, raw_volume
    from bars
    where date >= {{ recompute_from }}
    union all
    select security_id, date, raw_open, raw_high, raw_low, raw_close, raw_volume
    from bars_before_ranked
    where __lookback_rn <= {{ lookback_rows }}
),

price_state_ranked as (
    select security_id, price_basis_factor, split_basis_factor,
           row_number() over (partition by security_id order by date desc) as __state_rn
    from {{ state_rel }}
    where date < {{ recompute_from }}
),

price_state as (
    select security_id, price_basis_factor as __state_g, split_basis_factor as __state_gs
    from price_state_ranked
    where __state_rn = 1
),
{%- else %}
bars_read as (
    select security_id, date, raw_open, raw_high, raw_low, raw_close, raw_volume
    from bars
),
{%- endif %}

split_versioned as (
    select
        security_id,
        split_effective_date,
        numerator,
        denominator,
        row_number() over (
            partition by security_id, split_effective_date
            order by known_from desc, source_run_date desc
        ) as __split_rn
    from {{ split_rel }}
),

split_latest as (
    select security_id, split_effective_date, numerator, denominator
    from split_versioned
    where __split_rn = 1
),

dividend_versioned as (
    select
        security_id,
        ex_dividend_date,
        dividend,
        row_number() over (
            partition by security_id, ex_dividend_date
            order by known_from desc, source_run_date desc
        ) as __dividend_rn
    from {{ dividend_rel }}
),

dividend_latest as (
    select security_id, ex_dividend_date, dividend
    from dividend_versioned
    where __dividend_rn = 1
),

spinoff_versioned as (
    select
        security_id,
        spinoff_date,
        spinoff_value_per_share,
        row_number() over (
            partition by security_id, spinoff_date, spunoff_symbol
            order by known_from desc, source_run_date desc
        ) as __spinoff_rn
    from {{ spinoff_rel }}
),

spinoff_latest as (
    select security_id, spinoff_date, spinoff_value_per_share
    from spinoff_versioned
    where __spinoff_rn = 1
),

split_snapped as (
    select
        s.security_id,
        coalesce(n.next_trading_day, s.split_effective_date) as ex_date,
        s.numerator,
        s.denominator
    from split_latest s
    left join {{ next_trading_day_rel }} n
        on  n.calendar_date = s.split_effective_date
        and datediff(n.next_trading_day, s.split_effective_date) <= 7
    where s.numerator > 0 and s.denominator > 0
),

split_factor as (
    select
        security_id,
        ex_date,
        exp(sum(ln(cast(denominator as double) / cast(numerator as double)))) as price_factor,
        exp(sum(ln(cast(numerator as double) / cast(denominator as double)))) as split_ratio
    from split_snapped
    group by security_id, ex_date
),

dividend_snapped as (
    select
        d.security_id,
        coalesce(n.next_trading_day, d.ex_dividend_date) as ex_date,
        d.dividend
    from dividend_latest d
    left join {{ next_trading_day_rel }} n
        on  n.calendar_date = d.ex_dividend_date
        and datediff(n.next_trading_day, d.ex_dividend_date) <= 7
),

dividend_factor as (
    select security_id, ex_date, sum(dividend) as cash_dividend
    from dividend_snapped
    group by security_id, ex_date
),

spinoff_snapped as (
    select
        s.security_id,
        coalesce(n.next_trading_day, s.spinoff_date) as ex_date,
        s.spinoff_value_per_share
    from spinoff_latest s
    left join {{ next_trading_day_rel }} n
        on  n.calendar_date = s.spinoff_date
        and datediff(n.next_trading_day, s.spinoff_date) <= 7
    where s.spinoff_value_per_share > 0
),

spinoff_factor as (
    select security_id, ex_date, sum(spinoff_value_per_share) as spinoff_value_vendor_basis
    from spinoff_snapped
    group by security_id, ex_date
),

split_daily as (
    select b.security_id, b.date, b.raw_close,
           coalesce(s.price_factor, 1.0) as split_f
    from bars_read b
    left join split_factor s on s.security_id = b.security_id and s.ex_date = b.date
),

split_cumulative as (
    select security_id, date, raw_close, split_f,
           coalesce(exp(sum(ln(split_f)) over (
               partition by security_id order by date
               rows between 1 following and unbounded following)), 1.0) as split_adj_factor
    from split_daily
),

distribution as (
    select
        c.security_id, c.date, c.raw_close, c.split_f, c.split_adj_factor,
        d.cash_dividend,
        coalesce(d.cash_dividend, 0)
          + coalesce(sp.spinoff_value_vendor_basis, 0) / c.split_adj_factor as total_distribution
    from split_cumulative c
    left join dividend_factor d on d.security_id = c.security_id and d.ex_date = c.date
    left join spinoff_factor sp on sp.security_id = c.security_id and sp.ex_date = c.date
),

daily_factor as (
    select
        security_id, date, split_f, split_adj_factor, cash_dividend, total_distribution,
        raw_close / nullif(raw_close + total_distribution, 0) as div_f
    from distribution
),

cumulative as (
    select security_id, date,
           exp(sum(ln(split_f) + coalesce(ln(case when div_f > 0 then div_f end), 0.0)) over (
               partition by security_id order by date
               rows between 1 following and unbounded following)) as adj_factor
    from daily_factor
),

forward_factor as (
    select d.security_id, d.date,
           {% if recompute_from is not none %}coalesce(st.__state_g, 1.0) * {% endif %}exp(-sum(
               {% if recompute_from is not none %}case when d.date >= {{ recompute_from }} then {% endif %}
               ln(split_f) + coalesce(ln(case when div_f > 0 then div_f end), 0.0)
               {% if recompute_from is not none %}else 0.0 end{% endif %}) over (
               partition by d.security_id order by d.date
               rows between unbounded preceding and current row)) as price_basis_factor,
           {% if recompute_from is not none %}coalesce(st.__state_gs, 1.0) * {% endif %}exp(-sum(
               {% if recompute_from is not none %}case when d.date >= {{ recompute_from }} then {% endif %}
               ln(split_f)
               {% if recompute_from is not none %}else 0.0 end{% endif %}) over (
               partition by d.security_id order by d.date
               rows between unbounded preceding and current row)) as split_basis_factor
    from daily_factor d
    {% if recompute_from is not none %}left join price_state st on st.security_id = d.security_id{% endif %}
),

bars_with_factors as (
    select
        b.security_id,
        b.date,
        b.raw_open,
        b.raw_high,
        b.raw_low,
        b.raw_close,
        b.raw_volume,
        coalesce(c.adj_factor, 1.0)                                 as adj_factor,
        f.split_adj_factor,
        f.total_distribution,
        b.raw_open  * coalesce(c.adj_factor, 1.0)                   as open,
        b.raw_high  * coalesce(c.adj_factor, 1.0)                   as high,
        b.raw_low   * coalesce(c.adj_factor, 1.0)                   as low,
        b.raw_close * coalesce(c.adj_factor, 1.0)                   as close,
        b.raw_volume / nullif(f.split_adj_factor, 0)                as volume,
        lag(b.raw_close * coalesce(c.adj_factor, 1.0)) over (
            partition by b.security_id order by b.date
        )                                                           as prev_close,
        b.raw_close * b.raw_volume                                  as dollar_volume,
        sf.split_ratio                                              as split,
        f.cash_dividend                                             as dividend,
        ff.price_basis_factor,
        ff.split_basis_factor
    from bars_read b
    left join cumulative c
        on c.security_id = b.security_id and c.date = b.date
    left join daily_factor f
        on f.security_id = b.security_id and f.date = b.date
    left join forward_factor ff
        on ff.security_id = b.security_id and ff.date = b.date
    left join split_factor sf
        on sf.security_id = b.security_id and sf.ex_date = b.date
),

with_windows as (
    select
        *,
        (high + low + close) / 3                                    as typical_price,
        avg(volume) over (
            partition by security_id order by date
            rows between 20 preceding and 1 preceding
        )                                                           as __adv20_avg,
        count(volume) over (
            partition by security_id order by date
            rows between 20 preceding and 1 preceding
        )                                                           as __adv20_n
    from bars_with_factors
)

select
    security_id,
    date,
    raw_open,
    raw_high,
    raw_low,
    raw_close,
    raw_volume,
    close,
    adj_factor,
    split_adj_factor,
    total_distribution,
    close / nullif(prev_close, 0) - 1                           as returns,
    ln(close / nullif(prev_close, 0))                           as log_return,
    prev_close,
    (high - low) / nullif(prev_close, 0)                        as amplitude,
    (open - prev_close) / nullif(prev_close, 0)                 as gap_pct,
    dollar_volume,
    split,
    dividend,
    current_timestamp                                           as loaded_at,
    price_basis_factor,
    split_basis_factor,
    (raw_high + raw_low + raw_close) / 3                        as typical_price_asof,
    prev_close / nullif(adj_factor, 0)                          as prev_close_asof,
    case when __adv20_n = 20 then __adv20_avg end * split_adj_factor as adv20_asof
from with_windows

{% endmacro %}
