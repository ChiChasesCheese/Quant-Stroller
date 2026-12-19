-- singular test: the publication date must be strictly later than the settlement date (FINRA publishes ~T+8);
-- equal or earlier means the PIT derivation logic is broken and any downstream alignment would look ahead.
select *
from {{ ref('short_interest_delta') }}
where publication_date <= settlement_date
