{% macro raw_basis_factor(source_cte, permaticker_col, date_col, run_col, session_rule, prefix, requests_cte=none, price_relation=none, price_endpoint='stocks') %}
{%- if session_rule not in ['on_or_before', 'before'] -%}
    {{ exceptions.raise_compiler_error("raw_basis_factor: session_rule phải là 'on_or_before' hoặc 'before', nhận " ~ session_rule) }}
{%- endif -%}
{%- set _req_src = requests_cte or source_cte -%}

_rbf_{{ prefix }}_requests as (
    select distinct
        cast({{ permaticker_col }} as bigint) as permaticker,
        cast({{ date_col }} as date) as req_date,
        cast({{ run_col }} as date) as run_date
    from {{ _req_src }}
    where {{ permaticker_col }} is not null
      and {{ date_col }} is not null
      and {{ run_col }} is not null
),

_rbf_{{ prefix }}_runs as (
    select distinct run_date
    from _rbf_{{ prefix }}_requests
),

_rbf_{{ prefix }}_s_floor as (
    select
        r.run_date,
        coalesce(
            date_sub(
                max(l.run_date),
                {{ var('settle_window_days')['sharadar'][price_endpoint] }}
            ),
            date '0001-01-01'
        ) as s_floor
    from _rbf_{{ prefix }}_runs r
    left join {{ source('raw', 'raw_load_log') }} l
      on l.source = 'sharadar'
     and l.endpoint = '{{ price_endpoint }}'
     and l.run_date < r.run_date
    group by r.run_date
),

_rbf_{{ prefix }}_stocks as (
    select
        s.permaticker,
        s.date,
        cast(s.split_adj_close as double) as split_adj_close,
        cast(s.raw_close as double) as raw_close,
        r.run_date
    from {{ price_relation or source('raw', 'raw_sharadar_stocks') }} s
    join (
        select distinct permaticker, run_date
        from _rbf_{{ prefix }}_requests
    ) r
      on s.permaticker = r.permaticker
     and s.valid_from_run <= r.run_date
     and (s.valid_to_run is null or s.valid_to_run > r.run_date)
),

_rbf_{{ prefix }}_sessions as (
    select
        req.permaticker,
        req.req_date,
        req.run_date,
        coalesce(
            {%- if session_rule == 'on_or_before' %}
            max(case when s.date <= req.req_date then s.date end),
            {%- elif session_rule == 'before' %}
            max(case when s.date < req.req_date then s.date end),
            {%- endif %}
            min(s.date)
        ) as session_date
    from _rbf_{{ prefix }}_requests req
    left join _rbf_{{ prefix }}_stocks s
      on s.permaticker = req.permaticker
     and s.run_date = req.run_date
    group by req.permaticker, req.req_date, req.run_date
),

_rbf_{{ prefix }}_w_anchor as (
    select
        s.permaticker,
        s.run_date,
        min(s.date) as w_date
    from _rbf_{{ prefix }}_stocks s
    join _rbf_{{ prefix }}_s_floor sf
      on sf.run_date = s.run_date
    where s.date >= sf.s_floor
    group by s.permaticker, s.run_date
),

_rbf_{{ prefix }}_splits as (
    select
        a.permaticker,
        a.date as split_date,
        cast(a.value as double) as split_value,
        r.run_date
    from {{ source('raw', 'raw_sharadar_actions') }} a
    join (
        select distinct permaticker, run_date
        from _rbf_{{ prefix }}_requests
    ) r
      on a.permaticker = r.permaticker
     and a.valid_from_run <= r.run_date
     and (a.valid_to_run is null or a.valid_to_run > r.run_date)
    where a.action = 'split'
),

_rbf_{{ prefix }}_split_product as (
    select
        req.permaticker,
        req.req_date,
        req.run_date,
        case
            when count(case when sp.split_date is not null and (sp.split_value is null or sp.split_value <= 0) then 1 end) > 0 then cast(null as double)
            else coalesce(exp(sum(ln(case when sp.split_value > 0 then sp.split_value end))), 1.0)
        end as split_p
    from _rbf_{{ prefix }}_sessions req
    join _rbf_{{ prefix }}_s_floor sf
      on sf.run_date = req.run_date
    left join _rbf_{{ prefix }}_w_anchor w
      on w.permaticker = req.permaticker
     and w.run_date = req.run_date
    left join _rbf_{{ prefix }}_splits sp
      on sp.permaticker = req.permaticker
     and sp.run_date = req.run_date
     and sp.split_date > req.session_date
     and (w.w_date is null or sp.split_date <= w.w_date)
    where req.session_date is not null
      and req.session_date < sf.s_floor
    group by req.permaticker, req.req_date, req.run_date
),

_rbf_{{ prefix }}_result as (
    select
        req.permaticker,
        req.req_date,
        req.run_date,
        req.session_date,
        case
            when req.session_date is null then cast(null as double)
            when req.session_date >= sf.s_floor then sd.split_adj_close
            when w.w_date is not null then sw.split_adj_close
            else 1.0
        end as factor_close,
        case
            when req.session_date is null then cast(null as double)
            when req.session_date >= sf.s_floor then sd.raw_close
            when w.w_date is not null then
                case
                    when p.split_p is null or sw.raw_close is null then cast(null as double)
                    else sw.raw_close * p.split_p
                end
            else p.split_p
        end as factor_closeunadj
    from _rbf_{{ prefix }}_sessions req
    join _rbf_{{ prefix }}_s_floor sf
      on sf.run_date = req.run_date
    left join _rbf_{{ prefix }}_stocks sd
      on sd.permaticker = req.permaticker
     and sd.run_date = req.run_date
     and sd.date = req.session_date
    left join _rbf_{{ prefix }}_w_anchor w
      on w.permaticker = req.permaticker
     and w.run_date = req.run_date
    left join _rbf_{{ prefix }}_stocks sw
      on sw.permaticker = req.permaticker
     and sw.run_date = req.run_date
     and sw.date = w.w_date
    left join _rbf_{{ prefix }}_split_product p
      on p.permaticker = req.permaticker
     and p.req_date = req.req_date
     and p.run_date = req.run_date
),

_rbf_{{ prefix }}_out as (
    select
        src.*,
        res.factor_close as {{ prefix }}_close,
        res.factor_closeunadj as {{ prefix }}_closeunadj,
        res.session_date as {{ prefix }}_session_date
    from {{ source_cte }} src
    left join _rbf_{{ prefix }}_result res
      on res.permaticker = cast(src.{{ permaticker_col }} as bigint)
     and res.req_date = cast(src.{{ date_col }} as date)
     and res.run_date = cast(src.{{ run_col }} as date)
)
{% endmacro %}
