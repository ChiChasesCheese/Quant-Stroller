-- CFTC COT(legacy)清洗:vendor 列 -> 规范名 + 非商业净持仓。契约 id = cftc.cot。
-- 关键列 published_at(周二数据周五 15:30 ET 发布,归档时由 cot_published_at 打戳):
-- 下游一律按 published_at 对齐交易日,按 report_date 对齐 = 3 天 lookahead。
-- 未传 cot_path 时本链整体禁用(仓库级门控模式,同 edgar 链)——局部 dbt build 不因缺 var 编译失败。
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
