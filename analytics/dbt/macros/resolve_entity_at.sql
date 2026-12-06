{% macro resolve_entity_at(entity_alias, cik_column, date_column) %}
left join {{ ref('std_ip_legal_entity_version') }} as _ent
    on  _ent.cik = {{ entity_alias }}.{{ cik_column }}
    and {{ entity_alias }}.{{ date_column }} >= _ent.valid_from
    and (_ent.valid_to is null or {{ entity_alias }}.{{ date_column }} < _ent.valid_to)
{% endmacro %}
