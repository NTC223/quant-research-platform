with counts as (
    select
        count(case when capital_expenditure > 0 then 1 end) as positive_capex_count,
        count(case when capital_expenditure <> 0 then 1 end) as non_zero_capex_count
    from {{ ref('std_ac_cash_flow_statement') }}
),

rate as (
    select
        positive_capex_count,
        non_zero_capex_count,
        cast(positive_capex_count as double) / nullif(non_zero_capex_count, 0) as positive_rate
    from counts
)

select *
from rate
where positive_rate > 0.10
