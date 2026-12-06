with bars_versioned as (
    select
        security_id,
        trade_date as date,
        raw_close,
        vendor_adjusted_close,
        row_number() over (
            partition by security_id, trade_date
            order by known_from desc, source_run_date desc
        ) as __bar_rn
    from {{ ref('std_tx_daily_price_bar') }}
),

bars_latest as (
    select
        security_id,
        date,
        raw_close,
        vendor_adjusted_close
    from bars_versioned
    where __bar_rn = 1
),

vendor as (
    select
        security_id,
        date,
        raw_close,
        lag(raw_close) over (partition by security_id order by date) as prev_raw_close,
        vendor_adjusted_close,
        lag(vendor_adjusted_close) over (partition by security_id order by date) as prev_vendor_adjusted_close
    from bars_latest
),

compared as (
    select
        p.security_id,
        p.date,
        p.returns,
        v.vendor_adjusted_close / nullif(v.prev_vendor_adjusted_close, 0) - 1 as vendor_return,
        1e-4 + 0.001 / nullif(least(v.vendor_adjusted_close, v.prev_vendor_adjusted_close), 0)
             + 0.001 / nullif(least(v.raw_close, v.prev_raw_close), 0) as tolerance
    from {{ ref('__fam_price') }} p
    join vendor v on v.security_id = p.security_id and v.date = p.date
),

stats as (
    select
        count(*) as compared_rows,
        sum(case when abs(returns - vendor_return) > tolerance then 1 else 0 end) as mismatched_rows
    from compared
    where returns is not null and vendor_return is not null and tolerance is not null
)

select compared_rows, mismatched_rows, mismatched_rows / compared_rows as mismatch_rate
from stats
where mismatched_rows > 0.005 * compared_rows
