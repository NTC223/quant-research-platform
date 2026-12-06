{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ac_income_statement',
        tags=['layer::standardize', 'domain::accounting']
    )
}}

{{ std_fundamentals_model(
    columns={
        'revenue': 'cast(revenue as decimal(28,4))',
        'cost_of_revenue': 'cast(cor as decimal(28,4))',
        'gross_profit': 'cast(gp as decimal(28,4))',
        'research_and_development_expenses': 'cast(rnd as decimal(28,4))',
        'selling_general_and_administrative_expenses': 'cast(sgna as decimal(28,4))',
        'operating_expenses': 'cast(opex as decimal(28,4))',
        'operating_income': 'cast(opinc as decimal(28,4))',
        'interest_expense': 'cast(intexp as decimal(28,4))',
        'ebit': 'cast(ebit as decimal(28,4))',
        'ebitda': 'cast(ebitda as decimal(28,4))',
        'income_before_tax': 'cast(ebt as decimal(28,4))',
        'income_tax_expense': 'cast(taxexp as decimal(28,4))',
        'net_income_consolidated': 'cast(consolinc as decimal(28,4))',
        'net_income_noncontrolling': 'cast(netincnci as decimal(28,4))',
        'net_income': 'cast(netinc as decimal(28,4))',
        'preferred_dividends_impact': 'cast(prefdivis as decimal(28,4))',
        'net_income_common': 'cast(netinccmn as decimal(28,4))',
        'net_income_from_discontinued_operations': 'cast(netincdis as decimal(28,4))',
    },
    raw_basis={
        'eps_basic': ['eps', 'per_share', 'period', 'double'],
        'eps_diluted': ['epsdil', 'per_share', 'period', 'double'],
        'weighted_average_shs_out': ['shareswa', 'share_count', 'period', 'bigint'],
        'weighted_average_shs_out_dil': ['shareswadil', 'share_count', 'period', 'bigint'],
        'dividends_per_share': ['dps', 'per_share', 'period', 'double'],
    }
) }}
