-- 非商业净持仓 z-score 面板(contract_code × report_date):3 年(156 周)滚动窗,
-- 至少 52 个观测才出 z(暖机期 null)。z 严格 trailing(只用 ≤ 当期 report 的数据);
-- 消费端仍须按 published_at 投影到交易日(见 quant.data.cot.as_of_daily)。
{{ config(enabled=var('cot_path', '') != '') }}
with staged as (
    select * from {{ ref('stg_cot') }}
),
scored as (
    select
        *,
        avg(net_noncomm_frac) over w        as mu,
        stddev_pop(net_noncomm_frac) over w as sigma,
        count(net_noncomm_frac) over w      as n_obs
    from staged
    window w as (
        partition by contract_code
        order by report_date
        rows between 155 preceding and current row
    )
)
select
    contract_code,
    market_name,
    report_date,
    published_at,
    open_interest,
    net_noncomm,
    net_noncomm_frac,
    case
        when n_obs >= 52 and sigma > 0 then (net_noncomm_frac - mu) / sigma
    end as net_z
from scored
