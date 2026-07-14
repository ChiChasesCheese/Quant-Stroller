-- 日度 short-volume-ratio 面板(长表):svr = 卖空成交量占比。
-- 含做市商卖空,水平机械性偏高(中位数 ~40-50%)—— 研究用横截面相对值/z-score。
{{ config(enabled=var('short_volume_path', '') != '') }}
select
    date,
    symbol,
    short_volume,
    total_volume,
    short_volume / total_volume as svr
from {{ ref('stg_short_volume') }}
