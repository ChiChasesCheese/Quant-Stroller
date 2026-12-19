## 2026-08-20 · US fundamentals block: the same thing gives a different result in the US (qs-co3z, #706)

- **New**: `quant.alpha.fundamental_us` + `fundamental_us_specs`: **71 US fundamental factors in 9
  clusters**, matching the A-share 73 factors / 9 clusters dimension by dimension. Both markets share
  the same `FundamentalPanels` (formerly `CnFundamentalPanels`, which was already market-agnostic;
  renamed with an alias kept), so **CN-US differences are market differences, not differences
  between two pipelines**. Data source: SEC EDGAR FSDS (28.24M records / 16000 tickers /
  2011-12..2026-01). (#706)
- **Change**: `quant.data.fundamentals.bulk.CONCEPT_TAGS` goes from **9 to 40 concepts / 73 tag
  aliases**, completing the balance sheet, income statement and cash-flow statement. Seven tests pin
  the **alias mechanism**, not the arithmetic: what actually breaks at this layer is alias drift
  (ASC 606 moved revenue to `RevenueFromContractWithCustomer*`, cost of sales splits across filers,
  long-term debt has three spellings): priority order is preference order, a tag belongs to one
  concept only, custom extension tags (`version == adsh`) must be rejected, and when one filing
  reports several aliases the highest-priority one wins. (#706)
- **Fix**: three defects in my own implementation, all exposed only by running it. (1) The TTM
  builder was written as a concept x month x ticker triple loop (about 15M pandas filters on the
  real panel, would not finish) and in fact took only the "latest annual fact", which is exactly
  what one `merge_asof` does; it is now vectorised, and "same period last year" went from a
  quadratic search to `shift(12)`, which is the correct PIT definition (the YoY denominator should
  be the number **visible one year ago**). (2) Market-cap coverage was only 53.9%
  (`CommonStockSharesOutstanding` is reported by only 12.7k of 16k filers, and market cap is the
  denominator of the whole Value cluster); `share_count` now coalesces across four share-count
  concepts -> 62.3%. (3) In final assembly the MultiIndex had duplicates (EDGAR's ticker mapping is
  not injective, several CIKs share a symbol); they are now deduplicated explicitly at the stack
  seam. (#706)
- **Fix (data quality, decides whether any number can be trusted)**: in the first-run results the
  **excess SR of all arms was exactly -0.27** (26 rows) while absolute Sharpes clearly differed,
  which cannot be real. Root cause: the equal-weight market monthly return had **std 331%, 51.2%
  annualised**, dominated by penny-stock/OTC price errors (`NXTT 2022-06 +109544x` reverse split
  treated as a return, `DCTH +450x`, `CDIX +332x`). **The problem is the universe, not the
  statistics**: for A-shares dropping the smallest 30% by market cap is enough, but the US must add
  an institutionally investable screen (`price >= $5` + average daily turnover `>= $1M`) and truncate
  residual faults at the same line as `data_quality_gate` (|return| > 100%). After screening, the
  forward-return std falls from 331% to **13.0%**, and the sample from 347k to 267k. (#706)
- **Conclusion**: **fundamentals stand on their own in the US, and do not in A-shares.** Single
  factors with |t|>2: US 48/71 vs A-shares 27/73; the biggest gaps are exactly the factors that are
  nearly dead in A-shares: Quality (0.85->3.30), LowLeverage (0.58->3.15), DebtIssuance
  (0.53->3.45). Only Accruals (1.90 vs 1.04) and ProfitGrowth (1.94 vs 1.60) are stronger in
  A-shares, and the A-share Accruals relies on the growth-rate-difference construction added this
  round: **the earnings-manipulation signal is worth more in A-shares**. The interaction conclusion
  also reverses: in A-shares both forms hold (+54%), in the US only the conditioned C2 holds (+9%),
  and the blended C1 is actually below the price-volume baseline. **What to look at is not absolute
  Sharpe**: the price-volume arm has 0.67 but excess SR -0.02 and 13x turnover (it earns the market
  itself), while the fundamentals arm has 0.65 but excess **+0.51** and only 4x turnover; judging by
  absolute values alone leads to the wrong deployment call. Details in
  `research/fundamental_us.md`. (#706)
