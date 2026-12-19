-- CFTC COT (legacy) cleaning: vendor columns -> canonical names + non-commercial net position.
-- Contract id = cftc.cot.
-- Key column published_at (Tuesday data is released Friday 15:30 ET; stamped by cot_published_at at
-- archive time): downstream always aligns to trading days by published_at; aligning by report_date
-- = 3 days of look-ahead.
-- When cot_path is not passed the whole chain is disabled (warehouse-wide gating pattern, same as the
-- edgar chain), so a partial dbt build does not fail to compile for lack of the var.
{{ config(enabled=var('cot_path', '') != '') }}
with raw as (
    select * from read_parquet('{{ var("cot_path") }}')
)
select
    cftc_contract_market_code                              as contract_code,
    contract_market_name                                   as market_name,
    cast(report_date_as_yyyy_mm_dd as date)                as report_date,
    published_at,
    cast(open_interest_all as double)                      as open_interest,
    cast(noncomm_positions_long_all as double)             as noncomm_long,
    cast(noncomm_positions_short_all as double)            as noncomm_short,
    cast(comm_positions_long_all as double)                as comm_long,
    cast(comm_positions_short_all as double)               as comm_short,
    cast(noncomm_positions_long_all as double)
      - cast(noncomm_positions_short_all as double)        as net_noncomm,
    case
        when cast(open_interest_all as double) > 0 then
            (cast(noncomm_positions_long_all as double)
              - cast(noncomm_positions_short_all as double))
            / cast(open_interest_all as double)
    end                                                    as net_noncomm_frac
from raw
