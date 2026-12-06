{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_curated'),
        alias='curated_fact_insider_transaction',
        tags=['layer::curated', 'star_table']
    )
}}

with src as (
    select * from {{ ref('std_tx_insider_transaction') }}
),

src_with_cik as (
    select
        s.*,
        sec.cik
    from src as s
    left join {{ ref('std_pd_security') }} as sec
      on sec.security_id = s.security_id
),

resolved as (
    select
        s.security_id,
        {{ listing_key_expr('_sec') }} as listing_key,
        {{ company_key_expr('_co') }} as company_key,
        s.filing_date,
        s.form_type,
        s.row_number,
        s.insider_key,
        s.officer_title,
        s.is_director,
        s.is_officer,
        s.is_ten_percent_owner,
        s.transaction_date,
        s.security_ad_code,
        s.transaction_code,
        (s.transaction_code is null) as is_holding_report,
        s.shares_owned_before_transaction,
        s.transaction_shares,
        case
            when s.transaction_code is null then null
            when s.security_ad_code in ('NA', 'DA') then cast(s.transaction_shares as bigint)
            when s.security_ad_code in ('ND', 'DD') then -cast(s.transaction_shares as bigint)
            else null
        end as signed_transaction_shares,
        s.shares_owned_following_transaction,
        s.transaction_price_per_share,
        s.transaction_value,
        case
            when s.transaction_code is null then null
            when s.security_ad_code in ('NA', 'DA') then cast(s.transaction_value as decimal(28,4))
            when s.security_ad_code in ('ND', 'DD') then -cast(s.transaction_value as decimal(28,4))
            else null
        end as signed_transaction_value,
        s.security_title,
        s.direct_or_indirect,
        s.nature_of_ownership,
        s.date_exercisable,
        s.price_exercisable,
        s.expiration_date,
        s.known_from
    from src_with_cik as s
    {{ resolve_security_at('s', 'security_id', 'filing_date') }}
    {{ resolve_company_at('s', 'cik', 'filing_date') }}
)

select
    security_id,
    listing_key,
    company_key,
    filing_date,
    form_type,
    row_number,
    insider_key,
    officer_title,
    is_director,
    is_officer,
    is_ten_percent_owner,
    transaction_date,
    security_ad_code,
    transaction_code,
    is_holding_report,
    shares_owned_before_transaction,
    transaction_shares,
    signed_transaction_shares,
    shares_owned_following_transaction,
    transaction_price_per_share,
    transaction_value,
    signed_transaction_value,
    security_title,
    direct_or_indirect,
    nature_of_ownership,
    date_exercisable,
    price_exercisable,
    expiration_date,
    known_from,
    current_timestamp as loaded_at,
    {{ version_chain(['security_id', 'filing_date', 'form_type', 'insider_key', 'row_number']) }}
from resolved
