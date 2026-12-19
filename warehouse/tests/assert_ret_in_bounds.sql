-- singular test: daily returns should never show |ret|>50% (a data fault / unadjusted signal). More than 0 rows returned = failure.
select date, code, ret
from {{ ref('bars_cn') }}
where abs(ret) > 0.5
