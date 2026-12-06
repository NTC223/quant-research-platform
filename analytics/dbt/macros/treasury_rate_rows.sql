{% macro treasury_rate_rows() %}
(
    with tenor_series as (
        select series_id, tenor
        from {{ ref('std_cm_macro_series') }}
        where tenor is not null
    )

    select
        o.observation_date,
        s.tenor,
        o.observation_value as rate,
        o.source_run_date,
        o.known_from,
        o.known_from_basis
    from {{ ref('std_cm_macro_observation') }} o
    join tenor_series s
      on s.series_id = o.series_id
)
{% endmacro %}
