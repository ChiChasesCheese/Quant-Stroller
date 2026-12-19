-- Monthly per-ticker net-buyer-count ratio panel (Lakonishok-Lee 2001 / Cohen-Malloy-Pomorski 2012
-- convention: count heads, not shares -- share counts are unadjusted and polluted by huge routine grants).
-- Attribution month = month of filing_date (PIT: the event only exists after public acceptance; the
-- transaction month would look ahead).
-- Only open-market conviction trades P/S count; M/A/F/G (exercise/grant/tax withholding/gift) carry no info.
-- An insider with both sides in the same month is directed by net shares (net=0 is neutral: in the
-- denominator, not the numerator).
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
