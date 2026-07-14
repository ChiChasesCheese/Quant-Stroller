-- 半月频 ΔSI 面板:publication_date 是 PIT 对齐的唯一合法日期列
-- (settlement_date 对齐价格 = lookahead,契约 notes 有钉)。
{{ config(enabled=var('short_interest_path', '') != '') }}
select
    symbol,
    settlement_date,
    publication_date,
    short_interest,
    prev_short_interest,
    case
        when prev_short_interest > 0 then short_interest / prev_short_interest - 1
    end as delta_si,
    days_to_cover,
    market_class
from {{ ref('stg_short_interest') }}
