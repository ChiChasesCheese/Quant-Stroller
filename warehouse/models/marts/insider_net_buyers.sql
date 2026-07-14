-- 月度 per-ticker 净买人数比率面板(Lakonishok-Lee 2001 / Cohen-Malloy-Pomorski 2012 惯例:
-- 数人头,不数股数——股数未复权且被巨额例行授予污染)。
-- 归属月份 = filing_date 所在月(PIT:事件在公开受理后才存在;transaction 月会 lookahead)。
-- 只算公开市场 conviction 交易 P/S;M/A/F/G 等行权/授予/扣税/赠与不带信息。
-- 同一 insider 当月两边都有按净股数定方向(net=0 算中性,进分母不进分子)。
{{ config(enabled=var('insider_form4_path', '') != '') }}
with trades as (
    select
        date_trunc('month', filing_date) as month,
        ticker,
        insider_cik,
        sum(case when code = 'P' then coalesce(shares, 0) else -coalesce(shares, 0) end)
            as net_shares
    from {{ ref('stg_insider_form4') }}
    where code in ('P', 'S')
    group by 1, 2, 3
),

counts as (
    select
        month,
        ticker,
        count(*) filter (where net_shares > 0) as n_buyers,
        count(*) filter (where net_shares < 0) as n_sellers,
        count(*)                               as n_insiders
    from trades
    group by 1, 2
)

select
    month,
    ticker,
    n_buyers,
    n_sellers,
    n_insiders,
    cast(n_buyers - n_sellers as double) / n_insiders as net_buyer_ratio
from counts
