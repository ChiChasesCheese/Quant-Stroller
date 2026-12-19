-- Cleaning: drop suspended rows, compute true returns from pre_close (raw close.pct_change would book
-- an ex-dividend gap as a crash).
-- Source is raw parquet; --vars '{cn_price_path: ...}' points at the sealed raw partition (a fixture in tests).
with raw as (
    select * from read_parquet('{{ var("cn_price_path") }}')
)
select
    cast(date as date)                                    as date,
    code,
    open, high, low, close, volume,
    pre_close,
    case when pre_close > 0 then close / pre_close - 1 end as ret
from raw
where coalesce(paused, 0) = 0
