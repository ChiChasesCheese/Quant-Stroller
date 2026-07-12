-- bars:规范复权序列。ret 累乘成 total-return 指数(复权 close 代理)。
select
    date,
    code,
    close,
    volume,
    ret,
    exp(sum(ln(1 + ret)) over (partition by code order by date)) as tr_index
from {{ ref('stg_cn_price') }}
where ret is not null
