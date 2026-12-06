{% macro attr_fingerprint(columns) %}
xxhash64(to_json(struct({{ columns | join(', ') }}), map('ignoreNullFields', 'false')))
{% endmacro %}
