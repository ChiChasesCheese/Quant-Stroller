-- singular test: "filed" before the reporting period ends = data fault (real 2024q2 has 24/93k rows
-- with this kind of ddate-ahead slip; the Python decoding layer already blocks it, this guards the
-- regression: any row leaking into staging turns it red).
{{ config(enabled=var('edgar_fundamentals_path', '') != '') }}
select *
from {{ ref('stg_edgar_fundamentals') }}
where filed_date < period_end
