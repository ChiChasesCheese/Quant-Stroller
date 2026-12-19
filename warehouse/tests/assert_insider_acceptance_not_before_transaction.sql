-- singular test: acceptance date earlier than the transaction date = inverted dates = data fault (the
-- PIT anchor is the filing/acceptance date; inverted rows leaking into the signal would treat future
-- trades as already public). Staging is responsible for dropping them; this backstop asserts zero remain.
{{ config(enabled=var('insider_form4_path', '') != '') }}
select accession, ticker, filing_date, transaction_date
from {{ ref('stg_insider_form4') }}
where filing_date < transaction_date
