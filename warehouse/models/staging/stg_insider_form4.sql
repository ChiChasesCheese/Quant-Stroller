-- Clean the SEC Form 4 event stream (contract config/data_contracts/us_insider_form4.yaml, id = us.insider_form4):
-- (1) A 4/A amendment overrides the original event: for the same (issuer_cik, insider_cik,
--    transaction_date, code) keep only the whole group of rows from the latest filing (latest
--    filing_date; on a same-day tie 4/A wins). The dataset does not link amendments by accession,
--    so the event key is the backstop.
-- (2) filing_date < transaction_date (inverted dates) = data fault, dropped outright
--    (backstopped by the singular test assert_insider_acceptance_not_before_transaction; the real
--    archive has 19 such rows).
-- PIT hard line: signal time = filing_date (EDGAR acceptance date); never align prices on transaction_date (look-ahead).
-- Source is the archived raw parquet (scripts/form4_archive.py); --vars insider_form4_path points at it
-- (in tests conftest points it at the synthetic fixtures).
-- When insider_form4_path is not passed the whole chain is disabled (warehouse-wide gating pattern,
-- same as the cot/edgar chains), so a partial dbt build does not fail to compile for lack of the var.
{{ config(enabled=var('insider_form4_path', '') != '') }}
with raw as (
    select * from read_parquet('{{ var("insider_form4_path") }}')
),

typed as (
    select
        accession,
        ticker,
        issuer_cik,
        insider_cik,
        insider_name,
        form_type,
        cast(filing_date as date)      as filing_date,
        cast(transaction_date as date) as transaction_date,
        code,
        cast(shares as double)         as shares,
        cast(price as double)          as price,
        acquired_disposed
    from raw
    where cast(filing_date as date) >= cast(transaction_date as date)  -- (2) inverted dates = fault
),

with_winner as (
    select
        *,
        first_value(accession) over (
            partition by issuer_cik, insider_cik, transaction_date, code
            order by filing_date desc, (form_type = '4/A') desc, accession desc
        ) as winner_accession
    from typed
)

select
    accession, ticker, issuer_cik, insider_cik, insider_name, form_type,
    filing_date, transaction_date, code, shares, price, acquired_disposed
from with_winner
where accession = winner_accession  -- (1) amendment overrides original event
