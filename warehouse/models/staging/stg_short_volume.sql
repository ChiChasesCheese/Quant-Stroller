-- FINRA Reg SHO daily short volume (track B, contract id = us.short_volume). Flow != stock:
-- this is the day's short-sale volume, not open short positions (those are in stg_short_interest).
-- enabled gate: without the var the whole chain is disabled (same as stg_short_interest).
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
