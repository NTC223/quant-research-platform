{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_tx_insider_transaction',
        tags=['layer::standardize', 'domain::transaction']
    )
}}

{{ std_simple_model(
    source_table='raw_sharadar_insiders',
    natural_key=['ticker', 'date', 'formtype', 'ownername', 'rownum'],
    resolve='SEP',
    key_cols=['security_id', 'filing_date', 'form_type', 'insider_key', 'row_number'],

    columns={
        'filing_date': 'date',
        'form_type': 'formtype',
        'row_number': 'rownum',
        'insider_key': "concat('I', upper(substring(sha2(upper(trim(ownername)), 256), 1, 15)))",
        'officer_title': 'officertitle',
        'is_director': "(isdirector = 'Y')",
        'is_officer': "(isofficer = 'Y')",
        'is_ten_percent_owner': "(istenpercentowner = 'Y')",
        'transaction_date': 'transactiondate',
        'security_ad_code': 'securityadcode',
        'transaction_code': 'transactioncode',
        'shares_owned_before_transaction': 'sharesownedbeforetransaction',
        'transaction_shares': 'transactionshares',
        'shares_owned_following_transaction': 'sharesownedfollowingtransaction',
        'transaction_price_per_share': 'transactionpricepershare',
        'transaction_value': 'cast(transactionvalue as decimal(28,4))',
        'security_title': 'securitytitle',
        'direct_or_indirect': 'directorindirect',
        'nature_of_ownership': 'natureofownership',
        'date_exercisable': 'dateexercisable',
        'price_exercisable': 'priceexercisable',
        'expiration_date': 'expirationdate',
    },
    known_from_expr='filing_date'
) }}
