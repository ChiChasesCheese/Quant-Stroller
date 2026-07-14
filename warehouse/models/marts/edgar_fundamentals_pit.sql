-- PIT 事件面板 mart:每个 (cik, concept, 季度期) 的**首次披露**一行(PEAD 交易的是
-- 初次 print 的 surprise,不是后续 10-K/10-K/A 的重述),并带 n_vintages 记录该期
-- 共有几个 as-reported 版本(重述从不覆盖,只是没被选进首发行)。
-- 只保留季度长度(80-100 天)的 duration facts:同一 period_end 会以季/半年/九月/年
-- 多种口径重复申报,混用无意义(与 pit.select_duration 同一约定)。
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
