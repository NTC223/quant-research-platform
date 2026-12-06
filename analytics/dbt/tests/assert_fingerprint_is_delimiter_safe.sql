with pair as (
    select
        {{ attr_fingerprint(["cast('a||b' as string)", "cast(null as string)"]) }} as h_left,
        {{ attr_fingerprint(["cast('a' as string)", "cast('b' as string)"]) }} as h_right
)
select * from pair where h_left = h_right
