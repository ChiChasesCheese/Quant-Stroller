-- Daily short-volume-ratio panel (long table): svr = share of volume that is short sales.
-- Includes market-maker short sales, so the level is mechanically high (median ~40-50%); research
-- should use cross-sectional relative values / z-scores.
{{ config(enabled=var('short_volume_path', '') != '') }}
select
    date,
    symbol,
    short_volume,
    total_volume,
    short_volume / total_volume as svr
from {{ ref('stg_short_volume') }}
