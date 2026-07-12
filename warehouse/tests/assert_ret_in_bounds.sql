-- singular test:日收益不该有 |ret|>50%(数据故障/未复权的信号)。返回行数>0 = 失败。
select date, code, ret
from {{ ref('bars_cn') }}
where abs(ret) > 0.5
