with actions_live as (
    {{ sharadar_versions(source('raw', 'raw_sharadar_actions')) }}
),

seen as (
    select action, count(*) as row_count
    from actions_live
    group by action
)

select action, row_count
from seen
where action not in (
    'dividend',
    'split',
    'spinoff',
    'spinoffdividend',
    'tickerchangefrom',
    'tickerchangeto',
    'exchangefrom',
    'exchangeto',
    'listed',
    'delisted',
    'regulatorydelisting',
    'voluntarydelisting',
    'bankruptcyliquidation',
    'acquisitionby',
    'mergerfrom',
    'acquisitionof',
    'relation',
    'namechangefrom',
    'namechangeto',
    'mergerto',
    'spunofffrom',
    'adrratiosplit',
    'acquisitioncash',
    'acquisitionstock',
    'acquisitionelectcash',
    'acquisitionelectstock',
    'spacunitseparation',
    'spacmerger',
    'sicchangefrom',
    'sicchangeto',
    'initiated',
    'acquisitioncashusd',
    'acquisitioncashcad',
    'acquisitioncasheur',
    'acquisitioncommon',
    'acquisitionelectcashusd',
    'acquisitionelectcommon',
    'acquisitiondistributionstock',
    'acquisitiondistributioncashusd',
    'reorganizationfrom',
    'reorganizationto',
    'reorganizationpostsplitcommon'
)
