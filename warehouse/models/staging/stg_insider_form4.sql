-- 清洗 SEC Form 4 事件流(契约 config/data_contracts/us_insider_form4.yaml,id = us.insider_form4):
-- ① 4/A 修正覆盖原事件:同 (issuer_cik, insider_cik, transaction_date, code) 只留最新 filing
--    (filing_date 最新;同日平局 4/A 胜)的整组行——数据集不按 accession 关联修正,事件键兜底。
-- ② filing_date < transaction_date 的日期倒挂 = 数据故障,直接剔除
--    (singular 测试 assert_insider_acceptance_not_before_transaction 兜底;真实归档里有 19 行)。
-- PIT 生死线:信号时刻 = filing_date(EDGAR 受理日),绝不用 transaction_date 对齐价格(lookahead)。
-- 源是归档后的 raw parquet(scripts/form4_archive.py);--vars insider_form4_path 指向它
-- (测试里由 conftest 指向 fixtures 合成样本)。
-- 未传 insider_form4_path 时本链整体禁用(仓库级门控模式,同 cot/edgar 链)——局部 dbt build 不因缺 var 编译失败。
{{ config(enabled=var('insider_form4_path', '') != '') }}
with raw as (
    select * from read_parquet('{{ var("insider_form4_path") }}')
),

typed as (
    select
        accession,
        ticker,
        issuer_cik,
        insider_cik,
        insider_name,
        form_type,
        cast(filing_date as date)      as filing_date,
        cast(transaction_date as date) as transaction_date,
        code,
        cast(shares as double)         as shares,
        cast(price as double)          as price,
        acquired_disposed
    from raw
    where cast(filing_date as date) >= cast(transaction_date as date)  -- ② 倒挂 = 故障
),

with_winner as (
    select
        *,
        first_value(accession) over (
            partition by issuer_cik, insider_cik, transaction_date, code
            order by filing_date desc, (form_type = '4/A') desc, accession desc
        ) as winner_accession
    from typed
)

select
    accession, ticker, issuer_cik, insider_cik, insider_name, form_type,
    filing_date, transaction_date, code, shares, price, acquired_disposed
from with_winner
where accession = winner_accession  -- ① 修正覆盖原事件
