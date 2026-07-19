-- FINRA Reg SHO 日度 short volume(轨 B,契约 id = us.short_volume)。流量≠存量:
-- 这是当日卖空成交量,不是未平仓空头(那在 stg_short_interest)。
-- enabled 门控:缺 var 时整链禁用(同 stg_short_interest)。
{{ config(enabled=var('short_volume_path', '') != '') }}
select
    cast(date as date)                        as date,
    symbol,
    cast(short_volume as double)              as short_volume,
    cast(short_exempt_volume as double)       as short_exempt_volume,
    cast(total_volume as double)              as total_volume,
    market
from read_parquet('{{ var("short_volume_path") }}')
where total_volume > 0
