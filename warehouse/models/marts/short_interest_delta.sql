-- Semi-monthly delta-SI panel: publication_date is the only legitimate date column for PIT alignment
-- (aligning prices on settlement_date = look-ahead; pinned in the contract notes).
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
