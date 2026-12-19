-- singular test: the contract grain (symbol x funding_time) is unique; duplicate rows = archive overlap / parse error.
{{ config(enabled=var('crypto_funding_path', '') != '') }}
select symbol, funding_time, count(*) as n
from {{ ref('stg_crypto_funding') }}
group by symbol, funding_time
having count(*) > 1
