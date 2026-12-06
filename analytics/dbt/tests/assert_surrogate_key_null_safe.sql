with test_cases as (
    select
        {{ surrogate_key(['cast(null as string)', 'cast(null as date)']) }} as k_all_null,
        {{ surrogate_key(["'S1'", 'cast(null as date)']) }} as k_one_null,
        {{ surrogate_key(["'S1'", "date '2020-01-01'"]) }} as k_valid
)

select *
from test_cases
where k_all_null is not null
   or k_one_null is not null
   or k_valid is null
