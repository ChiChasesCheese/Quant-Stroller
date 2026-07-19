-- 清洗:crypto 永续 funding 事件流(契约 id = crypto.funding,grain symbol x funding_time)。
-- 源是 raw zip 归档 consolidate 后的 parquet;--vars '{crypto_funding_path: ...}' 指向它。
-- 整链 enabled 门控:缺 var 时本模型与全部下游/测试一并禁用——绝不写必需 var,
-- 否则任何不带本链 var 的 dbt build(别的切片的测试)会在 parse 期整体编译失败。
-- interval_hours 是承重列:8h/4h/2h 混制式,下游年化必须按 8760/interval_hours,严禁 3x365。
{{ config(enabled=var('crypto_funding_path', '') != '') }}
{% set p = var("crypto_funding_path", "") %}
with raw as (
    {% if p.endswith(".csv") %}
    select * from read_csv_auto('{{ p }}')
    {% else %}
    select * from read_parquet('{{ p }}')
    {% endif %}
)
select distinct
    symbol,
    cast(funding_time as timestamp) as funding_time,
    cast(funding_rate as double)    as funding_rate,
    cast(interval_hours as integer) as interval_hours,
    venue
from raw
where funding_rate is not null
  and interval_hours > 0
