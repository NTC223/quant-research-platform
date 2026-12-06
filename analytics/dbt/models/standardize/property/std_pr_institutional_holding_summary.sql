{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_pr_institutional_holding_summary',
        tags=['layer::standardize', 'domain::property']
    )
}}

{{ std_simple_model(
    source_table='raw_sharadar_holdings_ticker',
    natural_key=['ticker', 'date'],
    resolve='SEP',
    key_cols=['security_id', 'quarter_end_date'],

    columns={
        'quarter_end_date': 'date',
        'share_holders': 'shrholders',
        'share_units': 'cast(round(shrunits * 1000) as bigint)',
        'share_value': 'cast(shrvalue * 1000000 as decimal(28,4))',
        'call_holders': 'cllholders',
        'call_units': 'cast(round(cllunits * 1000) as bigint)',
        'call_value': 'cast(cllvalue * 1000000 as decimal(28,4))',
        'put_holders': 'putholders',
        'put_units': 'cast(round(putunits * 1000) as bigint)',
        'put_value': 'cast(putvalue * 1000000 as decimal(28,4))',
        'warrant_holders': 'wntholders',
        'warrant_units': 'cast(round(wntunits * 1000) as bigint)',
        'warrant_value': 'cast(wntvalue * 1000000 as decimal(28,4))',
        'debt_holders': 'dbtholders',
        'debt_units': 'cast(round(dbtunits * 1000) as bigint)',
        'debt_value': 'cast(dbtvalue * 1000000 as decimal(28,4))',
        'preferred_holders': 'prfholders',
        'preferred_units': 'cast(round(prfunits * 1000) as bigint)',
        'preferred_value': 'cast(prfvalue * 1000000 as decimal(28,4))',
        'fund_holders': 'fndholders',
        'fund_units': 'cast(round(fndunits * 1000) as bigint)',
        'fund_value': 'cast(fndvalue * 1000000 as decimal(28,4))',
        'unidentified_holders': 'undholders',
        'unidentified_units': 'cast(round(undunits * 1000) as bigint)',
        'unidentified_value': 'cast(undvalue * 1000000 as decimal(28,4))',
        'total_value': 'cast(totalvalue * 1000000 as decimal(28,4))',
        'percent_of_total': 'percentoftotal',
    },
    known_from_expr='date_add(quarter_end_date, 60)',
    where='date_add(date, 60) <= run_date',
    first_known_from_basis_label='assumed_filing_lag',
    first_known_from_roll_calendar='FED'
) }}
