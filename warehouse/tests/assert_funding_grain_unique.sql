-- singular 测试:契约 grain (symbol x funding_time) 唯一;重复行 = 归档重叠/解析错误。
{{ config(enabled=var('crypto_funding_path', '') != '') }}
select symbol, funding_time, count(*) as n
from {{ ref('stg_crypto_funding') }}
group by symbol, funding_time
having count(*) > 1
