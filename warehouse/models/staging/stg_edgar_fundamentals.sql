-- EDGAR bulk fundamentals staging (contract id = us.edgar_fundamentals).
-- Source = normalized records parquet exported by the Python-side bulk.parse_quarter (RECORD_COLS, UTC timestamps);
-- zip/cp1252/tag-drift normalization belongs to the Python decoding layer; SQL only does relational
-- modeling: natural-key dedup + dates landed as DATE.
-- When edgar_fundamentals_path is not passed the whole chain is disabled, so the shared full dbt build is unaffected.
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
    -- Land UTC timestamps as DATE explicitly in UTC: a plain cast uses the session time zone, and early-morning UTC would slip back a day
    cast(period_start at time zone 'UTC' as date) as period_start,
    cast(period_end at time zone 'UTC' as date)   as period_end,
    cast(filed_date at time zone 'UTC' as date)   as filed_date,
    value,
    form,
    unit
from dedup
where rn = 1
