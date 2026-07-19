-- singular 测试:svr 出界(<0 或 >1)= 数据故障信号(卖空量不可能超过总成交量)。
select *
from {{ ref('short_volume_ratio_daily') }}
where svr < 0 or svr > 1
