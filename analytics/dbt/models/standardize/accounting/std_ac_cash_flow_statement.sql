{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ac_cash_flow_statement',
        tags=['layer::standardize', 'domain::accounting']
    )
}}

{{ std_fundamentals_model(
    columns={
        'operating_cash_flow': 'cast(ncfo as decimal(28,4))',
        'investing_cash_flow': 'cast(ncfi as decimal(28,4))',
        'financing_cash_flow': 'cast(ncff as decimal(28,4))',
        'capital_expenditure': 'cast(capex as decimal(28,4))',
        'net_business_acquisitions': 'cast(ncfbus as decimal(28,4))',
        'net_investment_acquisitions': 'cast(ncfinv as decimal(28,4))',
        'net_debt_issuance': 'cast(ncfdebt as decimal(28,4))',
        'net_equity_issuance': 'cast(ncfcommon as decimal(28,4))',
        'dividends_paid': 'cast(ncfdiv as decimal(28,4))',
        'fx_effect_on_cash': 'cast(ncfx as decimal(28,4))',
        'net_change_in_cash': 'cast(ncf as decimal(28,4))',
        'stock_based_compensation': 'cast(sbcomp as decimal(28,4))',
        'depreciation_and_amortization': 'cast(depamor as decimal(28,4))',
    }
) }}
