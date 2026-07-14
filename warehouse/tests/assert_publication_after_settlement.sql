-- singular 测试:发布日必须严格晚于结算日(FINRA ~T+8 公示)——
-- 相等或更早意味着 PIT 派生逻辑坏了,任何下游对齐都会 lookahead。
select *
from {{ ref('short_interest_delta') }}
where publication_date <= settlement_date
