with windowed as (
    select
        security_id,
        date,
        loaded_at,
        price_basis_factor,
        split_basis_factor,
        adj_factor,
        split_adj_factor,
        prev_close,
        prev_close_asof,
        adv20_asof,
        avg(raw_volume / nullif(split_basis_factor, 0)) over (
            partition by security_id order by date rows between 20 preceding and 1 preceding
        ) * split_basis_factor as adv20_asof_recomputed,
        count(raw_volume) over (
            partition by security_id order by date rows between 20 preceding and 1 preceding
        ) as adv20_n_recomputed,
        split,
        raw_close,
        total_distribution,
        lag(loaded_at) over (partition by security_id order by date) as prev_loaded_at,
        lag(price_basis_factor) over (partition by security_id order by date) as prev_g,
        lag(split_basis_factor) over (partition by security_id order by date) as prev_gs,
        lag(adj_factor) over (partition by security_id order by date) as prev_adj,
        lag(split_adj_factor) over (partition by security_id order by date) as prev_split_adj,
        lead(date) over (partition by security_id order by date) as next_date
    from {{ ref('__fam_price') }}
)
select security_id, date
from windowed
where (
    prev_loaded_at is not null
    and prev_loaded_at = loaded_at
    and (
        abs((prev_g / nullif(price_basis_factor, 0)) - (prev_adj / nullif(adj_factor, 0))) > 1e-9 * abs(prev_adj / nullif(adj_factor, 0))
        or abs((prev_gs / nullif(split_basis_factor, 0)) - (prev_split_adj / nullif(split_adj_factor, 0))) > 1e-9 * abs(prev_split_adj / nullif(split_adj_factor, 0))
    )
)
or (
    next_date is null
    and (
        abs(adj_factor - 1.0) > 1e-9 * 1.0
        or abs(split_adj_factor - 1.0) > 1e-9 * 1.0
    )
)
or (
    abs(prev_close_asof * adj_factor - prev_close) > 1e-9 * abs(prev_close)
    or (adv20_n_recomputed = 20 and abs(adv20_asof - adv20_asof_recomputed) > 1e-9 * abs(adv20_asof_recomputed))
    or (adv20_n_recomputed = 20) <> (adv20_asof is not null)
    or adj_factor is null
    or split_adj_factor is null
    or price_basis_factor is null
    or split_basis_factor is null
    or adj_factor <= 0
    or split_adj_factor <= 0
    or price_basis_factor <= 0
    or split_basis_factor <= 0
)
or (
    prev_gs is not null
    and (
        abs(split_basis_factor - prev_gs * coalesce(split, 1.0)) > 1e-9 * abs(split_basis_factor)
        or abs(price_basis_factor - prev_g * coalesce(split, 1.0) * (case when raw_close > 0 and (raw_close + coalesce(total_distribution, 0.0)) > 0 then (raw_close + coalesce(total_distribution, 0.0)) / nullif(raw_close, 0) else 1.0 end)) > 1e-9 * abs(price_basis_factor)
    )
)
