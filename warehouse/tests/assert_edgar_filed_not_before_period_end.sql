-- singular 测试:报告期未结束就"已申报"= 数据故障(真实 2024q2 有 24/93k 行这类
-- ddate 前置手误;python 解码层已挡,这里守回归——任何一行漏进 staging 即红)。
{{ config(enabled=var('edgar_fundamentals_path', '') != '') }}
select *
from {{ ref('stg_edgar_fundamentals') }}
where filed_date < period_end
