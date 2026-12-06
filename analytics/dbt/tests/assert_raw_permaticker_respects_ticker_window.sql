with ticker_windows as (
    select distinct
        permaticker,
        firstpricedate,
        coalesce(lastpricedate, date '9999-12-31') as lastpricedate
    from {{ source('raw', 'raw_sharadar_tickers') }}
    where source_table = 'SEP'
),

stocks as (
    select distinct
        permaticker,
        ticker,
        date
    from {{ source('raw', 'raw_sharadar_stocks') }}
    where permaticker is not null
),

violations as (
    select
        s.permaticker,
        s.ticker,
        s.date
    from stocks s
    left anti join ticker_windows t
      on t.permaticker = s.permaticker
     and s.date between t.firstpricedate and t.lastpricedate
)

select * from violations
