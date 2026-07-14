-- 日频 funding 面板(mart):按 symbol x 日聚合当日结算的 funding 事件。
--   funding_day  = 当日实收累计(1x 空永续当日入账的 PnL,不放缩)
--   ann_funding  = 当日事件的年化均值,按各事件自己的 interval_hours 放缩
--                  (rate * 8760/interval_hours;混制式下硬编码 3x365 会把 4h 品种年化错一倍)
-- 与上游同一 enabled 门控(ref 到 disabled 模型会在 parse 期报错,必须一起禁用)。
{{ config(enabled=var('crypto_funding_path', '') != '') }}
select
    cast(funding_time as date)                          as date,
    symbol,
    venue,
    count(*)                                            as n_events,
    sum(funding_rate)                                   as funding_day,
    avg(funding_rate * (8760.0 / interval_hours))       as ann_funding
from {{ ref('stg_crypto_funding') }}
group by 1, 2, 3
