-- singular test: single-period |funding_rate| > 2% = data-fault signal. The threshold is 2% rather
-- than the intuitive 1% because real >1% prints were observed: SOLUSDT hit the -2.0% clamp cap
-- repeatedly in the FTX crash window (2022-11-09..11), with the interval switching live from 8h to 4h
-- to 2h; |rate| sits exactly at 0.02 and is real data.
-- Parse/unit errors (x100 and the like) overshoot 2% by a wide margin and are still caught.
-- More than 0 rows returned = failure.
{{ config(enabled=var('crypto_funding_path', '') != '') }}
select symbol, funding_time, funding_rate
from {{ ref('stg_crypto_funding') }}
where abs(funding_rate) > 0.02
