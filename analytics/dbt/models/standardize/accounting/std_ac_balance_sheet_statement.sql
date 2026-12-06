{{
    config(
        materialized='table',
        file_format='iceberg',
        schema=var('env_standardize'),
        alias='std_ac_balance_sheet_statement',
        tags=['layer::standardize', 'domain::accounting']
    )
}}

{{ std_fundamentals_model(
    columns={
        'total_assets': 'cast(assets as decimal(28,4))',
        'current_assets': 'cast(assetsc as decimal(28,4))',
        'non_current_assets': 'cast(assetsnc as decimal(28,4))',
        'cash_and_equivalents': 'cast(cashneq as decimal(28,4))',
        'investments': 'cast(investments as decimal(28,4))',
        'investments_current': 'cast(investmentsc as decimal(28,4))',
        'investments_non_current': 'cast(investmentsnc as decimal(28,4))',
        'receivables': 'cast(receivables as decimal(28,4))',
        'inventory': 'cast(inventory as decimal(28,4))',
        'property_plant_equipment_net': 'cast(ppnenet as decimal(28,4))',
        'goodwill_and_intangibles': 'cast(intangibles as decimal(28,4))',
        'tax_assets': 'cast(taxassets as decimal(28,4))',
        'total_liabilities': 'cast(liabilities as decimal(28,4))',
        'current_liabilities': 'cast(liabilitiesc as decimal(28,4))',
        'non_current_liabilities': 'cast(liabilitiesnc as decimal(28,4))',
        'payables': 'cast(payables as decimal(28,4))',
        'deferred_revenue': 'cast(deferredrev as decimal(28,4))',
        'deposits': 'cast(deposits as decimal(28,4))',
        'total_debt': 'cast(debt as decimal(28,4))',
        'debt_current': 'cast(debtc as decimal(28,4))',
        'debt_non_current': 'cast(debtnc as decimal(28,4))',
        'tax_liabilities': 'cast(taxliabilities as decimal(28,4))',
        'equity_parent': 'cast(equity as decimal(28,4))',
        'retained_earnings': 'cast(retearn as decimal(28,4))',
        'accumulated_other_comprehensive_income': 'cast(accoci as decimal(28,4))',
    }
) }}
