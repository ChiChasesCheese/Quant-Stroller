-- PIT event-panel mart: one row per (cik, concept, quarterly period) for the **first disclosure**
-- (PEAD trades the surprise of the initial print, not later 10-K/10-K/A restatements), with
-- n_vintages recording how many as-reported versions that period has (restatements never
-- overwrite; they just are not selected into the first-print row).
-- Keep only quarter-length (80-100 day) duration facts: the same period_end is filed repeatedly
-- on quarter / half-year / nine-month / annual bases, and mixing them is meaningless (same
-- convention as pit.select_duration).
{{ config(enabled=var('edgar_fundamentals_path', '') != '') }}
with quarterly as (
    select * from {{ ref('stg_edgar_fundamentals') }}
    where period_start is not null
      and date_diff('day', period_start, period_end) between 80 and 100
),
ranked as (
    select
        *,
        row_number() over (
            partition by cik, concept, period_end
            order by filed_date, form
        ) as vintage,
        count(*) over (partition by cik, concept, period_end) as n_vintages
    from quarterly
)
select
    ticker,
    cik,
    concept,
    period_start,
    period_end,
    filed_date,
    value,
    form,
    n_vintages
from ranked
where vintage = 1
