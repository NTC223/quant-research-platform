select 'enterprise_value' as t, cast(f.security_id as string) as entity, f.trade_date as event_date, f.known_from
from {{ ref('curated_fact_valuation_metric') }} f
left join {{ prev_session() }} cal
  on cal.calendar_date = f.trade_date
where f.known_from < case when cal.calendar_date is null or cal.is_session then f.trade_date else cal.prev_session end
union all
select 'ratio' as t, cast(f.reporting_security_id as string) as entity, doc.period_end_date as event_date, f.known_from
from {{ ref('curated_fact_vendor_financial_metric') }} f
join {{ ref('curated_dim_financial_report_document') }} doc
  on doc.document_key = f.document_key
left join {{ prev_session() }} cal
  on cal.calendar_date = doc.period_end_date
where f.known_from < case when cal.calendar_date is null or cal.is_session then doc.period_end_date else cal.prev_session end
union all
select 'index_membership' as t, cast(f.security_id as string) as entity, f.valid_from as event_date, f.known_from
from {{ ref('curated_bridge_index_membership') }} f
left join {{ prev_session() }} cal
  on cal.calendar_date = f.valid_from
where f.known_from < case when cal.calendar_date is null or cal.is_session then f.valid_from else cal.prev_session end
union all
select 'merger_acquisition' as t, cast(f.security_id as string) as entity, f.event_date as event_date, f.known_from
from {{ ref('curated_fact_merger_acquisition') }} f
left join {{ prev_session() }} cal
  on cal.calendar_date = f.event_date
where f.known_from < case when cal.calendar_date is null or cal.is_session then f.event_date else cal.prev_session end
union all
select 'symbol_change' as t, cast(f.security_id as string) as entity, f.change_date as event_date, f.known_from
from {{ ref('curated_fact_symbol_change') }} f
left join {{ prev_session() }} cal
  on cal.calendar_date = f.change_date
where f.known_from < case when cal.calendar_date is null or cal.is_session then f.change_date else cal.prev_session end
union all
select 'ipo_event' as t, cast(f.security_id as string) as entity, f.listing_date as event_date, f.known_from
from {{ ref('curated_fact_ipo_event') }} f
left join {{ prev_session() }} cal
  on cal.calendar_date = f.listing_date
where f.known_from < case when cal.calendar_date is null or cal.is_session then f.listing_date else cal.prev_session end
union all
select 'insider_transaction' as t, cast(f.security_id as string) as entity, f.transaction_date as event_date, f.known_from
from {{ ref('curated_fact_insider_transaction') }} f
left join {{ prev_session() }} cal
  on cal.calendar_date = f.transaction_date
where f.known_from < case when cal.calendar_date is null or cal.is_session then f.transaction_date else cal.prev_session end
union all
select 'spinoff' as t, cast(f.security_id as string) as entity, f.spinoff_date as event_date, f.known_from
from {{ ref('curated_fact_spinoff') }} f
left join {{ prev_session() }} cal
  on cal.calendar_date = f.spinoff_date
where f.known_from < case when cal.calendar_date is null or cal.is_session then f.spinoff_date else cal.prev_session end
union all
select 'material_event' as t, cast(f.cik as string) as entity, f.filing_date as event_date, f.known_from
from {{ ref('curated_fact_material_event') }} f
left join {{ prev_session() }} cal
  on cal.calendar_date = f.filing_date
where f.known_from < case when cal.calendar_date is null or cal.is_session then f.filing_date else cal.prev_session end
union all
select 'institutional_holding_summary' as t, cast(f.security_id as string) as entity, f.quarter_end_date as event_date, f.known_from
from {{ ref('curated_fact_institutional_holding_summary') }} f
left join {{ prev_session() }} cal
  on cal.calendar_date = f.quarter_end_date
where f.known_from < case when cal.calendar_date is null or cal.is_session then f.quarter_end_date else cal.prev_session end
