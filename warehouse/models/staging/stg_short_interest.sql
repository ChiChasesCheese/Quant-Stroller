-- FINRA semi-monthly consolidated short interest (track A, contract id = us.short_interest).
-- Source is the sealed snapshot parquet from scripts/finra_archive.py --export (normalized loader output).
-- enabled gate: without the var the whole chain is disabled, so others' full dbt builds do not break
-- for lack of a finra snapshot; the finra chain's own tests run with --select + explicit vars
-- (see tests/test_finra_slice.py).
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
