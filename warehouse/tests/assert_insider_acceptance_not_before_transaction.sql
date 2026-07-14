-- singular test:受理日早于交易日 = 日期倒挂 = 数据故障(PIT 锚是 filing/acceptance 日;
-- 倒挂行若混进信号会把未来的交易当成已公开)。staging 负责剔除,这里兜底断言零残留。
{{ config(enabled=var('insider_form4_path', '') != '') }}
select accession, ticker, filing_date, transaction_date
from {{ ref('stg_insider_form4') }}
where filing_date < transaction_date
