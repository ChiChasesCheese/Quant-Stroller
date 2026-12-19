-- singular test: svr out of range (<0 or >1) = data-fault signal (short volume cannot exceed total volume).
select *
from {{ ref('short_volume_ratio_daily') }}
where svr < 0 or svr > 1
