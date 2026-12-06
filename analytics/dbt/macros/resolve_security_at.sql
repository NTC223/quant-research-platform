{% macro resolve_security_at(event_alias, security_id_column, date_column, first_version_fallback=false) %}
{%- if not first_version_fallback -%}
left join {{ ref('std_ar_listing') }} as _sec
    on  _sec.security_id = {{ event_alias }}.{{ security_id_column }}
    and {{ event_alias }}.{{ date_column }} >= _sec.valid_from
    and ({{ _sec_valid_to_open() }} or {{ event_alias }}.{{ date_column }} < _sec.valid_to)
{%- else -%}
left join (
    select
        *,
        min(valid_from) over (partition by security_id) as _min_valid_from
    from {{ ref('std_ar_listing') }}
) as _sec
    on  _sec.security_id = {{ event_alias }}.{{ security_id_column }}
    and (
        ({{ event_alias }}.{{ date_column }} >= _sec.valid_from and ({{ _sec_valid_to_open() }} or {{ event_alias }}.{{ date_column }} < _sec.valid_to))
        or
        ({{ event_alias }}.{{ date_column }} < _sec.valid_from and _sec.valid_from = _sec._min_valid_from)
    )
{%- endif -%}
{% endmacro %}

{% macro _sec_valid_to_open() %}_sec.valid_to is null{% endmacro %}

{% macro listing_key_expr(sec_alias='_sec') %}
{{ surrogate_key([sec_alias ~ '.security_id', sec_alias ~ '.valid_from']) }}
{%- endmacro %}
