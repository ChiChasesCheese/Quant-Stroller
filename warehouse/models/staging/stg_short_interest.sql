-- FINRA 半月频 consolidated short interest(轨 A,契约 id = us.short_interest)。
-- 源是 scripts/finra_archive.py --export 的封印快照 parquet(loader 规范化输出)。
-- enabled 门控:缺 var 时整链禁用 —— 别人的全量 dbt build 不因缺 finra 快照而挂;
-- finra 链自己的测试用 --select + 显式 var 跑(见 tests/test_finra_slice.py)。
{{ config(enabled=var('short_interest_path', '') != '') }}
select
    symbol,
    cast(settlement_date as date)             as settlement_date,
    cast(publication_date as date)            as publication_date,
    cast(short_interest as double)            as short_interest,
    cast(prev_short_interest as double)       as prev_short_interest,
    cast(change_pct as double)                as change_pct,
    cast(avg_daily_volume as double)          as avg_daily_volume,
    cast(days_to_cover as double)             as days_to_cover,
    market_class
from read_parquet('{{ var("short_interest_path") }}')
where short_interest is not null
