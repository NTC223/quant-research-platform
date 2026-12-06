with splits as (
    select distinct
        security_id,
        split_effective_date,
        cast(numerator as double) / cast(denominator as double) as split_ratio
    from {{ ref('std_ev_stock_split') }}
    where numerator is not null
      and denominator is not null
      and denominator > 0
      and numerator > 0
      and numerator <> denominator
),

share_count_versions as (
    select
        'std_pd_share_count_observation' as model_name,
        'outstanding_shares' as metric_name,
        reporting_security_id as security_id,
        source_run_date,
        filing_date,
        cast(outstanding_shares as double) as metric_val,
        lag(cast(outstanding_shares as double)) over (
            partition by reporting_security_id, observation_date
            order by source_run_date, filing_date
        ) as prev_metric_val,
        lag(source_run_date) over (
            partition by reporting_security_id, observation_date
            order by source_run_date, filing_date
        ) as prev_source_run_date
    from {{ ref('std_pd_share_count_observation') }}
),

dividend_versions as (
    select
        'std_ev_cash_dividend' as model_name,
        'dividend' as metric_name,
        security_id,
        source_run_date,
        cast(null as date) as filing_date,
        cast(dividend as double) as metric_val,
        lag(cast(dividend as double)) over (
            partition by security_id, ex_dividend_date
            order by source_run_date
        ) as prev_metric_val,
        lag(source_run_date) over (
            partition by security_id, ex_dividend_date
            order by source_run_date
        ) as prev_source_run_date
    from {{ ref('std_ev_cash_dividend') }}
),

income_eps_basic_versions as (
    select
        'std_ac_income_statement' as model_name,
        'eps_basic' as metric_name,
        reporting_security_id as security_id,
        source_run_date,
        cast(null as date) as filing_date,
        cast(eps_basic as double) as metric_val,
        lag(cast(eps_basic as double)) over (
            partition by reporting_security_id, fiscal_year, period
            order by source_run_date, known_from
        ) as prev_metric_val,
        lag(source_run_date) over (
            partition by reporting_security_id, fiscal_year, period
            order by source_run_date, known_from
        ) as prev_source_run_date
    from {{ ref('std_ac_income_statement') }}
),

income_eps_diluted_versions as (
    select
        'std_ac_income_statement' as model_name,
        'eps_diluted' as metric_name,
        reporting_security_id as security_id,
        source_run_date,
        cast(null as date) as filing_date,
        cast(eps_diluted as double) as metric_val,
        lag(cast(eps_diluted as double)) over (
            partition by reporting_security_id, fiscal_year, period
            order by source_run_date, known_from
        ) as prev_metric_val,
        lag(source_run_date) over (
            partition by reporting_security_id, fiscal_year, period
            order by source_run_date, known_from
        ) as prev_source_run_date
    from {{ ref('std_ac_income_statement') }}
),

all_versions as (
    select * from share_count_versions
    union all
    select * from dividend_versions
    union all
    select * from income_eps_basic_versions
    union all
    select * from income_eps_diluted_versions
),

candidate_pairs as (
    select *
    from all_versions
    where prev_metric_val is not null
      and metric_val is not null
      and prev_source_run_date is not null
      and prev_metric_val <> 0
      and metric_val <> 0
      and (metric_val * prev_metric_val) > 0
),

violations as (
    select
        p.model_name,
        p.metric_name,
        p.security_id,
        p.prev_source_run_date,
        p.source_run_date,
        p.prev_metric_val,
        p.metric_val,
        s.split_effective_date,
        s.split_ratio
    from candidate_pairs p
    join splits s
      on s.security_id = p.security_id
     and s.split_effective_date between p.prev_source_run_date and p.source_run_date
    where abs(abs(p.metric_val / p.prev_metric_val) - s.split_ratio) <= 1e-6 * s.split_ratio
       or abs(abs(p.prev_metric_val / p.metric_val) - s.split_ratio) <= 1e-6 * s.split_ratio
)

select * from violations
