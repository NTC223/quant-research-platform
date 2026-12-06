{% macro earnings_announcement_rows() %}
(
    select
        cik,
        filing_date as announcement_date,
        source_run_date,
        known_from,
        known_from_basis
    from {{ ref('std_ev_material_event') }}
    where event_code = 22
)
{% endmacro %}
