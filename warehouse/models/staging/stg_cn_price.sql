-- 清洗:去停牌、用 pre_close 算真收益(raw close.pct_change 会把除息缺口记成暴跌)。
-- 源是 raw parquet;--vars '{cn_price_path: ...}' 指向封印后的 raw 分区(测试里指 fixture)。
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
