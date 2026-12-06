{% macro resolve_company_at(event_alias, cik_column, date_column, first_version_fallback=false) %}
{%- if not first_version_fallback -%}
left join {{ ref('std_ip_legal_entity_version') }} as _co
    on  _co.cik = {{ event_alias }}.{{ cik_column }}
    and {{ event_alias }}.{{ date_column }} >= _co.valid_from
    and (_co.valid_to is null or {{ event_alias }}.{{ date_column }} < _co.valid_to)
{%- else -%}
left join (
    select
        *,
        min(valid_from) over (partition by cik) as _min_valid_from
    from {{ ref('std_ip_legal_entity_version') }}
) as _co
    on  _co.cik = {{ event_alias }}.{{ cik_column }}
    and (
        ({{ event_alias }}.{{ date_column }} >= _co.valid_from and (_co.valid_to is null or {{ event_alias }}.{{ date_column }} < _co.valid_to))
        or
        ({{ event_alias }}.{{ date_column }} < _co.valid_from and _co.valid_from = _co._min_valid_from)
    )
{%- endif -%}
{% endmacro %}

{% macro company_key_expr(co_alias='_co') %}
{{ surrogate_key([co_alias ~ '.cik', co_alias ~ '.valid_from']) }}
{%- endmacro %}
