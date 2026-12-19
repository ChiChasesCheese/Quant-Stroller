-- Daily funding panel (mart): aggregates the funding events settled that day by symbol x day.
--   funding_day  = funding received that day, accumulated (PnL booked by a 1x short perp that day, unscaled)
--   ann_funding  = annualized mean of that day's events, scaled by each event's own interval_hours
--                  (rate * 8760/interval_hours; with mixed regimes a hard-coded 3x365 annualizes 4h symbols wrong by 2x)
-- Same enabled gate as upstream (a ref to a disabled model errors at parse time, so both must be disabled together).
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
