select security_id, quarter_end_date, source_run_date
from {{ ref('std_pr_institutional_holding_summary') }}
where date_add(quarter_end_date, 60) > source_run_date
