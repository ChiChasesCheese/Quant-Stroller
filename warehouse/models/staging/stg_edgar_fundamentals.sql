-- EDGAR bulk fundamentals staging(契约 id = us.edgar_fundamentals)。
-- 源 = python 侧 bulk.parse_quarter 导出的规范化 records parquet(RECORD_COLS,UTC 时戳);
-- zip/cp1252/tag 漂移归一属 python 解码层,SQL 只做关系建模:自然键去重 + 日期落到 DATE。
-- 未传 edgar_fundamentals_path 时本链整体禁用,共享的全量 dbt build 不受影响。
{{ config(enabled=var('edgar_fundamentals_path', '') != '') }}
with src as (
    select * from read_parquet('{{ var("edgar_fundamentals_path") }}')
),
dedup as (
    select
        *,
        row_number() over (
            partition by cik, concept, period_start, period_end, filed_date
            order by filed_date
        ) as rn
    from src
)
select
    ticker,
    cik,
    concept,
    -- UTC 时戳显式按 UTC 落成 DATE:直接 cast 会走 session 时区,凌晨 UTC 会倒退一天
    cast(period_start at time zone 'UTC' as date) as period_start,
    cast(period_end at time zone 'UTC' as date)   as period_end,
    cast(filed_date at time zone 'UTC' as date)   as filed_date,
    value,
    form,
    unit
from dedup
where rn = 1
