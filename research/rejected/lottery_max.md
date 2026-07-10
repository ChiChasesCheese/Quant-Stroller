# MAX Lottery-Aversion Cross-Sectional — REJECT (2026-07-10)

**Verdict: REJECT under the tightened (I)+(II) criteria — all three variants
end deeply negative and the long-only tilt falls below the diversifier floor.**

- Bali, Cakici, Whitelaw 2011 (JFE) MAX effect: long lowest-quintile
  trailing-21-day maximum-daily-return, short highest quintile.
- Cousins: 5-day MAX (short-window sensitivity) and 63-day realized skewness
  (both driven by the same "lottery-preference / right-tail overpricing"
  mechanism).
- Universe: the committed US baseline — 90 tickers, 22 years (2004-01 → 2026-06)
  — filtered to individual STOCKS only (74 names, ETF sleeves removed to avoid
  diluting a mechanism that relies on single-name spikes).
- Signal builder: `panel_signal(score, frac=0.2, long_short=True,
  ascending=True)` — monthly rebalance, quintile L/S, 0.5 gross long / 0.5
  gross short.
- Trial budget: **n_trials=3** (the honest count of specifications tried:
  MAX21, MAX5, skew63). `use_ledger_trials=False` to keep this experiment's
  DSR self-contained.
- Costs: 5 bps/side headline, 10 bps/side robustness.
- Code: `src/quant/alpha/lottery.py`, `research/lottery_max_e2e.py`,
  `tests/test_lottery.py` (16 tests, all green).

## Result table (basket-level, dollar-neutral L/S)

| Variant             | Fold Sharpes                                   | Mean | Worst | Sharpe (full OOS) | Max DD   | 2x-cost Sharpe | Verdict |
|---------------------|------------------------------------------------|------|-------|-------------------|----------|----------------|---------|
| **max_lottery_21**  | `-0.87 / -0.91 / -1.32 / -0.46 / -1.01`        | -0.91 | -1.32 | **-0.914**        | -61.4%   | -1.010         | REJECT  |
| max_lottery_5       | `+0.67 / -0.93 / -1.12 / -0.81 / -0.74`        | -0.59 | -1.12 | -0.662            | -55.4%   | -0.773         | REJECT  |
| realized_skew_63    | `-1.24 / +0.31 / -0.43 / -0.43 / -0.90`        | -0.54 | -1.24 | -0.549            | -33.7%   | -0.630         | REJECT  |
| max_lottery_21 (LO) | mean +0.46, worst +0.30 (long-only low quint.) | +0.46 | +0.30 | +0.435            | -34.4%   | (n/a)          | REJECT  |

All four fail `deflated_sharpe`. The three L/S variants are consistently
negative across folds AND under a doubled cost basis; the long-only tilt
survives directionally but its standalone Sharpe (+0.44) does not clear the
(II) diversifier threshold of 0.5.

## Acceptance criteria — per-line failure

- **(I.1) basket 5-fold OOS Sharpe ≥ 1.0 with worst-fold ≥ 0** — FAIL.
  Headline is **-0.91** (mean fold), worst fold is **-1.32**. All 5 folds
  negative for the 21-day variant.
- **(I.2) OOS Sharpe ≥ 0.5 (net of cost) AND corr < 0.4 vs existing book** —
  FAIL on standalone. Correlations vs the committed book proxies are
  **negative** (SPY buy-hold: -0.44, cs_mom sectors: -0.33, trend-SPY:
  -0.36) — so the L/S IS mechanically dollar-neutral and negatively
  correlated (this is the "机械性低相关" the tightened teachings call out) —
  but standalone Sharpe is **-0.91**, not ≥ 0.5.
- **(II)守门条件**:
  - **2x cost survival**: NO — Sharpe worsens from -0.91 to -1.01 at 10 bps.
  - **2022 defensive claim**: The L/S accidentally lands at Sharpe **+0.76**
    in the 2022 hike bear (defensive stocks outperformed mega-cap growth),
    but this isolated positive window doesn't rescue a book that lost
    money in 4/5 of the sampled regimes (COVID -2.01, bull 2020-21 -1.16,
    recent 2023-25 -1.30) — and the sign was not pre-declared as defensive.
  - **Not a single-symbol headline**: this is a basket by construction.
  - **No blacklisted symbols**: only US equity, 2004-2026.

## Why it fails (mechanism)

On a narrow **mega-cap survivorship-adjusted** US universe (74 names,
mostly household big-caps), the MAX ranking becomes a **momentum proxy**
rather than a lottery-preference filter. In this universe the highest-MAX
quintile is dominated by structural growth winners (NVDA, TSLA, AMD, META,
NFLX, ...) whose realized right-tail comes from *repeating* upside — the
opposite of the "flash-in-the-pan speculative small-cap" Bali-Cakici-Whitelaw
originally studied. The sign of the trade **inverts**: long-boring / short-lottery
becomes a systematic short-momentum bet, which loses through 2020-2021 and
2023-2025 mega-cap rallies.

Reading the regime table confirms this — the ONE window where the sign works
is 2022 (rate-hike bear, mega-caps crashed), and the L/S makes +7.7% there.
Everywhere else it hemorrhages. That is a pure momentum inverse, not a
lottery premium.

This aligns with the recent `rerun_cross_sectional.py` cluster of REJECTs
(BAB / residual mom / 52wh) on the wider PIT S&P 500 universe under
n_trials=5, and with the earlier CN alpha-zoo composite that included
`max_lottery` in a 300-factor blend without survival. **The whole low-vol
/ low-MAX / low-skew "lottery-aversion" family is exhausted in modern
US equity under honest DSR accounting.**

## Regime decomposition (headline max_lottery_21 L/S, 1x cost)

| Regime           | Days | Total return | Sharpe   | Max DD    |
|------------------|------|--------------|----------|-----------|
| gfc_2008         | 0    | NaN          | NaN      | NaN       |
| covid_2020       | 62   | -6.7%        | **-2.01**| -8.2%     |
| hike_2022        | 251  | +7.7%        | +0.76    | -7.2%     |
| bull_2020_2021   | 422  | -17.8%       | -1.16    | -22.4%    |
| recent_2023_2025 | 752  | -26.4%       | -1.30    | -30.0%    |
| **full OOS**     | 2828 | **-58.6%**   | **-0.91**| **-61.4%**|

(`gfc_2008` empty because the 5-fold OOS test folds start at n/2 = ~2015 —
by construction the concatenated OOS series doesn't overlap 2007-09.)

## What would move this off REJECT (guardrail for future retries)

1. **Wider universe with true small/micro-caps**: the original MAX effect is
   most robust in the bottom size deciles, which our 90-name baseline
   excludes by construction. On the PIT S&P 500 universe (`sp500_pit_adjusted`
   in `research/rerun_cross_sectional.py`) BAB / residual mom / 52wh already
   REJECT — so even that widening probably doesn't lift it. A true small-cap
   universe (Russell 2000 constituents) with data would be the real test.
2. **Industry-neutralization** to strip the mega-cap-growth beta out of the
   MAX ranking. That's a distinct experiment; the raw signal above is the
   Bali-Cakici-Whitelaw specification.
3. **Combining with a defensive volatility target** (macro overlay) to
   force the L/S into 2022-like environments only — but that is a
   regime-conditional overlay, not an alpha, and the BACKLOG has
   independently REJECTED this class of overlay (#28 / #45).

None of the three is a small tweak. This closes the family on the current
data baseline.

## Deliverables (all committed on this branch)

- Factor: `src/quant/alpha/lottery.py` (`MaxLottery`, `RealizedSkewness`,
  panel functions).
- Tests: `tests/test_lottery.py` (16 tests, all green — factor shape/dtype,
  empty/NaN tolerance, truncation-invariance / no-look-ahead, numerical
  correctness against a hand-computed value, cross-checking a vectorized
  rolling.max path against a naive per-row loop).
- E2E script: `research/lottery_max_e2e.py` (loads the 74-stock baseline,
  runs 3 L/S variants + long-only + 2x-cost check, correlation matrix,
  regime decomposition — reproducible offline).
- Ledger rows: 7 new REJECTs added to `research/ledger/` for family names
  `max_lottery_21`, `max_lottery_5`, `realized_skew_63`, their `_2x`
  counterparts, and `max_lottery_21_LO`.
