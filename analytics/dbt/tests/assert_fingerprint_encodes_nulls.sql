with pair as (
    select
        {{ attr_fingerprint(["cast('x' as string)", "cast(null as string)"]) }} as h_with_null,
        {{ attr_fingerprint(["cast('x' as string)"]) }} as h_without_field
)
select * from pair where h_with_null = h_without_field
