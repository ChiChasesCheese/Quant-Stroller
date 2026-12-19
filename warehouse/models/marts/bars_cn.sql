-- bars: canonical adjusted series. ret compounds into a total-return index (proxy for adjusted close).
select
    date,
    code,
    close,
    volume,
    ret,
    exp(sum(ln(1 + ret)) over (partition by code order by date)) as tr_index
from {{ ref('stg_cn_price') }}
where ret is not null
