{% macro maintain_iceberg_tables(tables, older_than, retain_last=1) %}
{%- for table in tables -%}
    {{ log("Bắt đầu bảo trì bảng Iceberg: " ~ table, info=True) }}

    {%- set rewrite_query -%}
        CALL system.rewrite_data_files(table => '{{ table }}')
    {%- endset -%}

    {%- set expire_query -%}
        CALL system.expire_snapshots(table => '{{ table }}', older_than => TIMESTAMP '{{ older_than }} 00:00:00', retain_last => {{ retain_last }})
    {%- endset -%}

    {%- if execute -%}
        {{ log("Running rewrite_data_files for " ~ table ~ ": " ~ rewrite_query, info=True) }}
        {%- do run_query(rewrite_query) -%}

        {{ log("Running expire_snapshots for " ~ table ~ ": " ~ expire_query, info=True) }}
        {%- do run_query(expire_query) -%}
    {%- endif -%}
{%- endfor -%}
{% endmacro %}
