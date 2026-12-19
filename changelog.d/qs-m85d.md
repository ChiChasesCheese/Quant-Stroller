## 2026-10-19 · Earnings-calendar reader + SP500Universe NA ticker fix (qs-m85d, #780)

- **New**: `quant.data.shared_calendar.shared_earnings_calendar`: `us.calendar_earnings` of the xch
  shared mirror (2015 onward; actual/expected EPS, surprise %, pre/post-market) previously had a
  contract but no reader; it splits the EODHD code from the exchange suffix (keeping `_old`
  entities), dedupes across windows keeping the latest, and gives no surprise when there is no
  expectation.
- **Fix**: when `SP500Universe` (and `BroadUSUniverse`) read the constituents CSV, pandas treated the
  real tickers `NA` / `NAN` / `NULL` as missing values, which crashed the sorting in
  `tickers_in_range`; it now uses `keep_default_na=False`. First consumer: the "good-news gap-up
  chase" event study `research/good_news_gaps_e2e.py` (#780).
