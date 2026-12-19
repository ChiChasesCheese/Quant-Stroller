-- Non-commercial net position z-score panel (contract_code x report_date): 3-year (156-week) rolling
-- window, z only emitted with at least 52 observations (null during warm-up). z is strictly trailing
-- (uses only data up to and including the current report); consumers must still project onto
-- trading days by published_at (see quant.data.cot.as_of_daily).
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
