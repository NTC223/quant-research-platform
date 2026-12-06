{% macro fam_rolling_body(price_rel, benchmark_rel, trading_day_rel, recompute_from=none, lookback_rows=0) %}

with price_raw as (
    select
        security_id,
        date,
        log_return,
        raw_high,
        raw_low,
        raw_volume,
        prev_close_asof,
        price_basis_factor,
        split_basis_factor
    from {{ price_rel }}
),

{%- if recompute_from is not none %}
price_before_ranked as (
    select
        p.*,
        row_number() over (partition by p.security_id order by p.date desc) as __lookback_rn
    from price_raw p
    where p.date < {{ recompute_from }}
),

price_read as (
    select
        security_id, date, log_return, raw_high, raw_low, raw_volume, prev_close_asof, price_basis_factor, split_basis_factor
    from price_raw
    where date >= date_sub({{ recompute_from }}, 370)
    union all
    select
        security_id, date, log_return, raw_high, raw_low, raw_volume, prev_close_asof, price_basis_factor, split_basis_factor
    from price_before_ranked
    where __lookback_rn <= {{ lookback_rows }}
      and date < date_sub({{ recompute_from }}, 370)
),

benchmark_read as (
    select date, log_return
    from {{ benchmark_rel }}
    where date >= date_sub({{ recompute_from }}, 370)
),
{%- else %}
price_read as (
    select
        security_id, date, log_return, raw_high, raw_low, raw_volume, prev_close_asof, price_basis_factor, split_basis_factor
    from price_raw
),

benchmark_read as (
    select date, log_return
    from {{ benchmark_rel }}
),
{%- endif %}

trading_days as (
    select
        trade_date,
        lag(trade_date) over (order by trade_date) as prev_trading_date
    from {{ trading_day_rel }}
),

price_base as (
    select
        p.security_id,
        p.date,
        p.log_return,
        p.raw_high,
        p.raw_low,
        p.raw_volume,
        p.prev_close_asof,
        p.price_basis_factor,
        p.split_basis_factor,
        b.log_return as bench_log_return,
        td.prev_trading_date,
        lag(p.date) over (partition by p.security_id order by p.date) as prev_date,
        lag(p.price_basis_factor) over (partition by p.security_id order by p.date) as prev_price_basis_factor
    from price_read p
    left join benchmark_read b
        on p.date = b.date
    left join trading_days td
        on p.date = td.trade_date
),

price_terms as (
    select
        security_id,
        date,
        log_return,
        log_return * log_return as log_return_sq,
        raw_high,
        raw_low,
        raw_volume,
        prev_close_asof,
        price_basis_factor,
        split_basis_factor,
        prev_date,
        prev_price_basis_factor / nullif(price_basis_factor, 0.0) as adjustment_factor_daily,
        case
            when raw_high is null or raw_low is null then null
            when prev_close_asof is null then raw_high - raw_low
            else greatest(raw_high - raw_low, abs(raw_high - prev_close_asof), abs(raw_low - prev_close_asof))
        end as tr,
        case
            when raw_high is null or raw_low is null then null
            when prev_close_asof is null then (raw_high - raw_low) * price_basis_factor
            else greatest(raw_high - raw_low, abs(raw_high - prev_close_asof), abs(raw_low - prev_close_asof)) * price_basis_factor
        end as tr_g,
        raw_volume / nullif(split_basis_factor, 0.0) as vol_adj,
        case
            when raw_high > 0.0 and raw_low > 0.0 and raw_high >= raw_low
            then power(ln(raw_high / raw_low), 2)
            else null
        end as pv_term,
        case
            when log_return is not null and bench_log_return is not null and prev_date = prev_trading_date
            then log_return
        end as pair_r,
        case
            when log_return is not null and bench_log_return is not null and prev_date = prev_trading_date
            then bench_log_return
        end as pair_m,
        case
            when log_return is not null and bench_log_return is not null and prev_date = prev_trading_date
            then log_return * bench_log_return
        end as pair_rm,
        case
            when log_return is not null and bench_log_return is not null and prev_date = prev_trading_date
            then log_return * log_return
        end as pair_rr,
        case
            when log_return is not null and bench_log_return is not null and prev_date = prev_trading_date
            then bench_log_return * bench_log_return
        end as pair_mm,
        unix_date(date) as u_date
    from price_base
),

windows_aggregated as (
    select
        security_id,
        date,
        raw_high,
        raw_low,
        price_basis_factor,
        split_basis_factor,
        adjustment_factor_daily,
        count(tr) over w_row_14 as __count_tr_14,
        sum(tr_g) over w_row_14 as __sum_tr_g_14,

        count(tr) over w_row_20 as __count_tr_20,
        sum(tr_g) over w_row_20 as __sum_tr_g_20,

        count(vol_adj) over w_row_30 as __count_vol_30,
        sum(vol_adj) over w_row_30 as __sum_vol_30,

        count(vol_adj) over w_row_252 as __count_vol_252,
        sum(vol_adj) over w_row_252 as __sum_vol_252,

        {% for n, n_min in [(10, 5), (20, 10), (30, 14), (60, 28), (90, 42), (120, 56), (150, 70), (180, 83)] %}
        count(log_return) over w_cal_{{ n }} as __n_ret_{{ n }},
        sum(log_return) over w_cal_{{ n }} as __sum_r_{{ n }},
        sum(log_return_sq) over w_cal_{{ n }} as __sum_rr_{{ n }},
        count(pv_term) over w_cal_{{ n }} as __n_pv_{{ n }},
        avg(pv_term) over w_cal_{{ n }} as __avg_pv_{{ n }},
        {% endfor %}
        {% for n, n_min in [(30, 14), (60, 28), (90, 42), (360, 166)] %}
        count(pair_r) over w_cal_{{ n }} as __n_pair_{{ n }},
        sum(pair_r) over w_cal_{{ n }} as __sum_pair_r_{{ n }},
        sum(pair_m) over w_cal_{{ n }} as __sum_pair_m_{{ n }},
        sum(pair_rm) over w_cal_{{ n }} as __sum_pair_rm_{{ n }},
        sum(pair_rr) over w_cal_{{ n }} as __sum_pair_rr_{{ n }},
        sum(pair_mm) over w_cal_{{ n }} as __sum_pair_mm_{{ n }},
        {% endfor %}
        u_date
    from price_terms
    window
        w_row_14 as (partition by security_id order by date rows between 13 preceding and current row),
        w_row_20 as (partition by security_id order by date rows between 20 preceding and 1 preceding),
        w_row_30 as (partition by security_id order by date rows between 30 preceding and 1 preceding),
        w_row_252 as (partition by security_id order by date rows between 251 preceding and current row),
        {% for n in [10, 20, 30, 60, 90, 120, 150, 180, 360] %}
        w_cal_{{ n }} as (partition by security_id order by u_date range between {{ n - 1 }} preceding and current row){% if not loop.last %},{% endif %}
        {% endfor %}
),

windows_regression as (
    select
        *,
        {% for n, n_min in [(30, 14), (60, 28), (90, 42), (360, 166)] %}
        (__n_pair_{{ n }} * __sum_pair_mm_{{ n }} - __sum_pair_m_{{ n }} * __sum_pair_m_{{ n }}) as __vm_{{ n }},
        (__n_pair_{{ n }} * __sum_pair_rr_{{ n }} - __sum_pair_r_{{ n }} * __sum_pair_r_{{ n }}) as __vr_{{ n }},
        (__n_pair_{{ n }} * __sum_pair_rm_{{ n }} - __sum_pair_r_{{ n }} * __sum_pair_m_{{ n }}) as __crm_{{ n }}{% if not loop.last %},{% endif %}
        {% endfor %}
    from windows_aggregated
),

rolling_metrics as (
    select
        date,
        security_id,
        {% for n, n_min in [(10, 5), (20, 10), (30, 14), (60, 28), (90, 42), (120, 56), (150, 70), (180, 83)] %}
        cast(case
            when __n_ret_{{ n }} >= {{ n_min }}
            then sqrt(greatest(0.0, (__n_ret_{{ n }} * __sum_rr_{{ n }} - __sum_r_{{ n }} * __sum_r_{{ n }}) / (__n_ret_{{ n }} * (__n_ret_{{ n }} - 1)))) * sqrt(252.0)
            else null
        end as double) as historical_volatility_{{ n }},
        {% endfor %}
        {% for n, n_min in [(10, 5), (20, 10), (30, 14), (60, 28), (90, 42), (120, 56), (150, 70), (180, 83)] %}
        cast(case
            when __n_pv_{{ n }} >= {{ n_min }}
            then sqrt(greatest(0.0, __avg_pv_{{ n }} / (4.0 * ln(2.0)))) * sqrt(252.0)
            else null
        end as double) as parkinson_volatility_{{ n }},
        {% endfor %}
        {% for n, n_min in [(30, 14), (60, 28), (90, 42), (360, 166)] %}
        cast(case
            when __n_pair_{{ n }} >= {{ n_min }} and __vm_{{ n }} > 0.0
            then __crm_{{ n }} / __vm_{{ n }}
            else null
        end as double) as beta_last_{{ n }}_days_spy,
        {% endfor %}
        {% for n, n_min in [(30, 14), (60, 28), (360, 166)] %}
        cast(case
            when __n_pair_{{ n }} >= {{ n_min }} and __vm_{{ n }} > 0.0 and __vr_{{ n }} > 0.0
            then __crm_{{ n }} / sqrt(__vr_{{ n }} * __vm_{{ n }})
            else null
        end as double) as correlation_last_{{ n }}_days_spy,
        {% endfor %}
        {% for n, n_min in [(60, 28), (90, 42), (360, 166)] %}
        cast(case
            when __n_pair_{{ n }} >= {{ n_min }} and __vm_{{ n }} > 0.0
            then abs(__crm_{{ n }} / __vm_{{ n }}) * sqrt(__vm_{{ n }} / (__n_pair_{{ n }} * (__n_pair_{{ n }} - 1.0))) * sqrt(252.0)
            else null
        end as double) as systematic_risk_last_{{ n }}_days,
        {% endfor %}
        {% for n, n_min in [(30, 14), (60, 28), (90, 42), (360, 166)] %}
        cast(case
            when __n_pair_{{ n }} >= {{ n_min }} and __vm_{{ n }} > 0.0
            then sqrt(greatest(0.0, (__vr_{{ n }} - power(__crm_{{ n }} / __vm_{{ n }}, 2) * __vm_{{ n }}) / (__n_pair_{{ n }} * (__n_pair_{{ n }} - 1.0)))) * sqrt(252.0)
            else null
        end as double) as unsystematic_risk_last_{{ n }}_days,
        {% endfor %}
        cast(case
            when __count_tr_14 = 14
            then (__sum_tr_g_14 / 14.0) / nullif(price_basis_factor, 0.0)
        end as double) as atr14,
        cast(case
            when __count_tr_20 = 20 and ((__sum_tr_g_20 / 20.0) / nullif(price_basis_factor, 0.0)) > 0.0
            then (raw_high - raw_low) / ((__sum_tr_g_20 / 20.0) / nullif(price_basis_factor, 0.0))
            else null
        end as double) as atr_ratio,
        cast(case
            when __count_vol_30 = 30
            then (__sum_vol_30 / 30.0) * split_basis_factor
        end as double) as adv30,
        cast(case
            when __count_vol_252 = 252
            then __sum_vol_252 * split_basis_factor
        end as double) as volume_sum_252,
        cast(adjustment_factor_daily as double) as adjustment_factor_daily,
        current_timestamp as loaded_at
    from windows_regression
)

select * from rolling_metrics

{% endmacro %}
