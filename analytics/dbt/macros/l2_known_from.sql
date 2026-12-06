{% macro l2_known_from(cal_alias, date_expr, at_or_after_cutoff_expr) %}
case when {{ cal_alias }}.is_session and ({{ at_or_after_cutoff_expr }}) then ({{ date_expr }}) else {{ cal_alias }}.prev_session end
{% endmacro %}

{% macro et_local(ts_expr) %}
from_utc_timestamp(to_utc_timestamp({{ ts_expr }}, current_timezone()), 'America/New_York')
{% endmacro %}

{% macro et_date(ts_expr) %}
cast({{ et_local(ts_expr) }} as date)
{% endmacro %}

{% macro et_after_cutoff(ts_expr) %}
date_format({{ et_local(ts_expr) }}, 'HH:mm:ss') >= '09:00:00'
{% endmacro %}

{% macro at_time_after_cutoff(time_et_literal) %}
{%- if time_et_literal >= '09:00' -%}
true
{%- else -%}
false
{%- endif -%}
{% endmacro %}
