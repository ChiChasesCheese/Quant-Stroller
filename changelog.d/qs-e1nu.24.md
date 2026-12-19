## 2026-08-30 · audit_bars gains a series-semantics declaration: negative rates are no longer treated as bad data (qs-e1nu.24, #712)

- **New**: `quant.data.quality.SeriesSemantics` (`"price"` | `"level"`), `audit_bars(...,
  semantics=)` and `cross_market_close_panel(..., semantics=)`. **The default `"price"` is
  bit-for-bit unchanged** (the golden test `test_price_semantics_unchanged` pins it: default and
  explicit price are equal in the name/severity/message/detail of every check, and not one criterion
  is missing).
- **Fix**: `cross_market_close_panel` calls `raise_if_failed()` on every **retained** series, and the
  `OHLC<=0` criterion of `_check_ohlc` misjudges the whole negative-rate era as a defect on yield
  levels (measured on the committed archive: DE1Y **2092** negative-value days / FR3M 2127 / ES3M
  1913 / DE10Y 788; the 10 days of US3M are the 2008/2020 bill squeezes, which are real market
  behaviour). So the helper was **unusable** on yield panels, and `research/bond_term_carry_prep.py`
  and `research/cn_fut_carry_round2.py` could only re-implement its semantics inline.
- **Wider scope (the ticket understated it)**: more than one criterion implies price semantics, so
  **five** are designed into the interface at once instead of building a half-seam that fixes a
  single criterion. (1) The positivity assertion of `ohlc_sanity`; (2) `constant_series` (when a
  central bank pins a rate, close genuinely does not move) goes FAIL->WARN; (3) `zero_volume_bars`
  of `staleness` (yield panels have no meaningful volume) is counted only under price; (4)
  `log(x_t/x_{t-1})` in `outliers` is **undefined** once a series crosses zero (a positive control
  measured NaN), so level mode measures absolute steps instead; (5) `quote_bounce` /
  `ohlc_basis_consistency` **do not appear** under level: the former infers bid-ask bounce from the
  first-order autocorrelation of `close.pct_change()`, the latter asks about the **adjustment** basis
  of open/close, and yields have neither. **Skipping is better than confidently answering the wrong
  question.**
- **The direction is "which questions can be asked", not "loosen the gate"** (precedent #648:
  reports are not muted, raise arms only the price side). Under level `raise_if_failed` is just as
  fatal; flat stretches are still reported as WARN.
- **What replaced the positivity assertion is a self-scaled bad-print criterion**, not an absolute
  threshold, and this was forced by measurement: a threshold of "5.0 absolute jump (500bp, far above
  any real intraday move)" **missed** a `0.000` false print in a 4.9% series, because 4.9 < 5.0. Any
  constant big enough to ignore a 0.05% series is big enough to miss a bad print in a 4.9% series.
  The criterion now uses the series' **own** `median(|dx|)` as scale and requires "goes out and comes
  back" (`_LEVEL_SPIKE_REVERSION`), so a **one-way** policy step is not judged a defect (pinned by a
  positive control). For a fully pinned rate, scale=0 => any move is anomalous, which is exactly the
  "one bad print on a pinned curve" case.
- **Not done (deliberately)**: the `"return"` semantics named on the ticket is **not implemented**.
  It has no caller today, and it is not "level under another name": the whole inference of
  `_check_quote_bounce` (first-order autocorrelation of `close.pct_change()`) means **something
  else** when the column already holds returns. Guessing without a real caller would produce exactly
  the half-seam this epic exists to eliminate.
