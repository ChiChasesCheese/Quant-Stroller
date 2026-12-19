-- Cleaning: crypto perpetual funding event stream (contract id = crypto.funding, grain symbol x funding_time).
-- Source is the parquet consolidated from the raw zip archive; --vars '{crypto_funding_path: ...}' points at it.
-- Whole-chain enabled gate: without the var this model and all downstream models/tests are disabled
-- together. Never write a required var, otherwise any dbt build without this chain's var (other slices'
-- tests) fails to compile entirely at parse time.
-- interval_hours is load-bearing: mixed 8h/4h/2h regimes; downstream annualization must use
-- 8760/interval_hours, never 3x365.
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
