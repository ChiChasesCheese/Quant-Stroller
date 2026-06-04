# TSMOM (Time-Series Momentum) — rejected on 2026-06-04

**Author**: `agent/research-2026-06-04-tsmom`
**Status**: rejected — does not strictly clear any of the three acceptance
criteria on the traditional-market universe accessible to this sandbox
(SPY + MSFT + GLD + RUT). Implementation, tests, and validation harness
are kept on this branch (not in main) so the negative result is
reproducible and so a future agent with broader data access can re-test
without rebuilding from scratch.

---

## 1 · What was tried

A faithful single-horizon (and optional 1+3+12-month ensemble) implementation
of Moskowitz, Ooi & Pedersen (2012) "Time Series Momentum":

  - Per-asset signal: `s_i,t = 1{R_i,t-skip..t-lookback > 0}` (long-only)
  - Inverse-vol sizing: `raw_w_i,t = s_i,t * (target_vol / sigma_i,t)`
  - Gross-exposure cap to 1.0 (no leverage)
  - Monthly rebalance (`rebalance_days=21`)
  - Strictly causal (every rolling stat `.shift(1)`-ed)
  - 14 unit tests covering shape, dtype, warmup zeros, gross cap, off-signal
    zeros, NaN handling, look-ahead invariance, rebalance ffill, ensemble
    semantics, closed-form weight match, and full PortfolioEngine smoke.

Code: `src/quant/strategy/tsmom.py`
Tests: `tests/test_tsmom.py` — `uv run pytest tests/test_tsmom.py -q` → 14 passed.

## 2 · Selection rationale (a priori — why this should have worked)

The repo had eleven strategies before this round. Reading across them, the
gap I identified was: every existing trend / momentum strategy is either
**cross-sectional** (cs_momentum, dual_momentum, momentum_tilted_rp,
topk_momentum_rp) or **Donchian-event-driven** (trend_following). None
implement the original Moskowitz formulation — sign of per-asset trailing
return × inverse-vol — which is the alpha source behind every major
CTA / managed-futures fund (AQR Style Premia Trend, MAN AHL, Winton).

TSMOM's defining property — *crisis alpha* in 2022-style stocks-and-bonds-
down regimes — directly addresses what the existing strategies do not.
That makes it an *a priori* high-value addition.

## 3 · Backtest setup

Universe (traditional, primary):
  - SPY (OStochastic dump, 2000 → 2025, full OHLC)
  - MSFT (davynoe/ms-pred, 1986 → 2025, full OHLC)
  - GLD (Anthonyfam open+close, 2000 → 2025)
  - RUT (Anthonyfam open+close, 1987 → 2025, Russell 2000 index)

Universe (crypto, cross-check only):
  - BTC (coinmetrics, 2010 → 2025)
  - ETH (coinmetrics, 2015 → 2025)

Window: 2010-01-01 → 2025-08-29 (3,941 trading days = 15.6 years).
Costs: 5 bps/side traditional, 10 bps/side crypto.

Defaults (all literature, not tuned):
  - lookback_days = 252, skip_days = 21
  - vol_window = 60, target_vol = 0.15
  - rebalance_days = 21, periods_per_year = 252

Harness: `research/tsmom_backtest.py`. Full JSON dump:
`research/tsmom_results.json`. Reproduces with one command:
`uv run python -m research.tsmom_backtest`.

## 4 · Results

### 4.1 Full-sample headline (traditional, 4-asset basket)

| Strategy           | Sharpe | CAGR    | MaxDD   | Total Return | Bars |
|--------------------|--------|---------|---------|--------------|------|
| TSMOM default      | 0.815  | 10.97%  | -25.54% |      409.26% | 3941 |
| Equal-weight B&H   | 0.868  | 12.92%  | -26.89% |      568.41% | 3941 |

TSMOM underperforms equal-weight buy-and-hold on the same basket in absolute
return *and* in Sharpe. MaxDD is slightly better (-25.5% vs -26.9%) but the
edge is well within model uncertainty.

### 4.2 Walk-forward 70/30 (true OOS, 2010-2020 train + 2020-2025 test)

| Strategy   | Sharpe | CAGR  | MaxDD   |
|------------|--------|-------|---------|
| TSMOM OOS  | 0.766  | 8.27% | -17.02% |

OOS Sharpe is **0.766**, missing the criterion-1 threshold of 1.0 by 0.234.

### 4.3 5-fold expanding walk-forward

| Fold | Window                  | OOS Sharpe | CAGR    | MaxDD   |
|------|-------------------------|------------|---------|---------|
| 1    | 2013-01-04 → 2015-07-16 |      1.153 | 15.01%  |  -7.63% |
| 2    | 2015-07-17 → 2018-01-25 |      0.949 | 11.95%  | -14.03% |
| 3    | 2018-01-26 → 2020-08-06 |      0.613 | 10.51%  | -25.54% |
| 4    | 2020-08-07 → 2023-02-16 |      0.408 |  4.69%  | -17.19% |
| 5    | 2023-02-17 → 2025-08-29 |      1.637 | 21.52%  | -11.24% |

Mean fold Sharpe = 0.952; median = 0.949. Two of five folds clear 1.0 but
three fall significantly below, with the COVID-and-aftermath folds (3, 4)
showing the worst drag. Cross-fold spread is wide enough (0.41 → 1.64) to
fail the "Sharpe stable" half of criterion 1.

### 4.4 Parameter-stability grid (full sample)

| Config                  | Sharpe | CAGR   | MaxDD   | Delta vs default |
|-------------------------|--------|--------|---------|------------------|
| default(252/21/60/0.15) | 0.815  | 10.97% | -25.54% |   0.00%          |
| lookback=189 (9M)       | 0.765  | 10.16% | -25.54% |  -6.1%           |
| lookback=315 (15M)      | 0.715  |  9.64% | -26.90% | -12.3%           |
| vol_window=30           | 0.832  | 11.28% | -25.37% |  +2.1%           |
| vol_window=120          | 0.805  | 10.93% | -25.97% |  -1.2%           |
| skip=0                  | 0.701  |  9.17% | -27.42% | -14.0%           |
| target_vol=0.10         | 0.785  | 10.31% | -25.54% |  -3.7%           |
| target_vol=0.20         | 0.812  | 11.04% | -25.54% |  -0.4%           |
| ensemble(1/3/12M)       | 0.751  |  9.62% | -24.66% |  -7.9%           |

Range 0.701 → 0.832 (~16% of default). Comfortably within the 30% stability
band the brief specifies. The strategy is **not** overfit; this is just
what the literature parameter centre produces on this universe.

### 4.5 Regime decomposition (TSMOM vs equal-weight B&H)

| Regime                            | TSMOM Sh | B&H Sh  | TSMOM MaxDD | B&H MaxDD | TSMOM CAGR | B&H CAGR |
|-----------------------------------|----------|---------|-------------|-----------|------------|----------|
| 2010-2019 (pre-COVID baseline)    |   0.784  |  0.898  |   -21.32%   |  -14.95%  |    9.71%   |  11.74%  |
| 2020-2021 (COVID + reflation)     |   0.903  |  1.076  |   -25.54%   |  -26.89%  |   17.80%   |  24.36%  |
| 2022 (Fed tightening bear)        |  -0.855  | -0.753  |   -16.19%   |  -22.40%  |  -11.04%   | -16.88%  |
| 2023-2025 (recovery + AI rally)   |   1.549  |  1.660  |   -11.24%   |  -11.68%  |   19.76%   |  22.18%  |

The 2022 row is the one TSMOM is theoretically designed for — it does win
on **MaxDD** (-16.2% vs -22.4%, a 6.2 pp reduction) and on **CAGR**
(-11.0% vs -16.9%, a 5.8 pp reduction). But the Sharpe is *worse* because
TSMOM's lower return is on top of a much-lower-vol equity curve, and the
brief asks for "表现强" (strong performance) — a 6 pp drawdown reduction
without a positive Sharpe is hedging value but not "strong" by any honest
hedge-fund grading rubric. The strategy "did its job" in 2022 in the
weakest possible way.

### 4.6 Correlation matrix (daily returns, traditional 4-asset basket)

|                  | TSMOM | B&H   | dual_mom | risk_par | trend_fol | univ_rp | bb_rev |
|------------------|-------|-------|----------|----------|-----------|---------|--------|
| TSMOM            | 1.000 | 0.849 |   0.772  |   0.867  |   0.455   |  0.855  |  0.579 |
| dual_momentum    | 0.772 | 0.731 |   1.000  |   0.716  |   0.413   |  0.697  |  0.480 |
| risk_parity      | 0.867 | 0.982 |   0.716  |   1.000  |   0.538   |  0.818  |  0.552 |
| trend_following  | 0.455 | 0.516 |   0.413  |   0.538  |   1.000   |  0.477  |  0.053 |
| universal_rp     | 0.855 | 0.781 |   0.697  |   0.818  |   0.477   |  1.000  |  0.540 |
| bb_reversion     | 0.579 | 0.550 |   0.480  |   0.552  |   0.053   |  0.540  |  1.000 |

TSMOM's minimum correlation against any existing strategy is **0.455** (vs
trend_following). The criterion-2 threshold is 0.4, so TSMOM **misses by
0.055**. The blind-spot it would have filled has already been mostly filled
by bb_reversion, which is uncorrelated with trend_following at 0.053. There
is not enough orthogonal alpha left in the equity-only universe for TSMOM
to add unique diversification value.

### 4.7 Crypto cross-check (BTC + ETH, 50/50 cash-shared)

| Strategy           | Sharpe | CAGR    | MaxDD   |
|--------------------|--------|---------|---------|
| TSMOM crypto       |  1.583 |  38.01% | -36.46% |
| BTC+ETH 50/50 B&H  |  1.541 | 135.21% | -88.07% |

Crypto regime breakdown:

| Regime                          | TSMOM Sharpe | TSMOM MaxDD |
|---------------------------------|--------------|-------------|
| 2010-2019 (pre-COVID baseline)  |     1.931    |   -30.92%   |
| 2020-2021 (COVID + reflation)   |     1.797    |   -19.85%   |
| 2022 (Fed tightening bear)      |    -0.927    |   -15.28%   |
| 2023-2025 (recovery + AI rally) |     1.112    |   -21.66%   |

On crypto, TSMOM clears every threshold — Sharpe 1.58, MaxDD less than
half of B&H, and 2022 limited to -15% drawdown (vs BTC's -77% peak-to-
trough). This is exactly the *survivorship-bias-on-a-rocketship* effect
the brief warns about: crypto's relentless decade-long uptrend makes
any long-or-flat strategy look heroic. We log it here for completeness
but do not use it to override the traditional-market verdict.

## 5 · Why it didn't clear the bar

Three honest reasons, ranked by importance:

**5.1 The accessible universe is structurally too narrow for TSMOM.** The
strategy's distinguishing alpha lives in *cross-asset diversification* —
the original 1+3+12-month TSMOM paper rebalances across 58 futures
contracts spanning equities, bonds, currencies, and commodities. Within
the sandbox's `raw.githubusercontent.com`-only allowlist we found four
traditional instruments — three of which (SPY, MSFT, RUT) are US equity
and pairwise correlated above 0.85. The portfolio collapses to "long
US equity, with one gold sleeve and a slow regime gate", which is structurally
similar to dual_momentum's risk-on / risk-off rotation and to risk_parity's
inverse-vol basket. The correlation matrix in §4.6 makes this concrete:
TSMOM correlates at 0.85+ with both. No surprise its Sharpe also looks
similar.

**5.2 The 2010-2025 sample is biased toward TSMOM's weak regime.** TSMOM
earns its keep when the signal flips off well before a sustained
drawdown. The accessible sample contains *one* such regime (2022) and
*fourteen years* of US-equity bull trend (2010-2019, 2020-2021 ex-March,
2023-2025) where TSMOM is mostly fully long and only differs from B&H
by the friction of 12 monthly rebalances per year. The 2008 GFC and the
2000-2002 dot-com bust — both textbook TSMOM crisis-alpha events —
are outside the sample because we have less than 5 years of MSFT/SPY
pre-2010 *aligned* with GLD (GLD launched November 2004; RUT and SPY
each have full coverage back further, but we anchor to GLD).

**5.3 The 2022 bear was too brief.** 2022's peak-to-trough was ~9 months
(Jan to Oct). With a 12-month lookback and monthly rebalance, TSMOM's
signal flips off in mid-Q2, exactly when the worst single-day drawdowns
were happening. It misses the entry to the descent (already short by
mid-Apr would have helped; flat by mid-Jun is only mildly defensive)
and the timing of the late-2022 / early-2023 reversal pushes the
signal-back-on event well after the actual bottom. A 6-month TSMOM
would have done better but is not the literature canonical choice;
exposing it as a tunable knob and tuning it on this sample is the
in-sample peeking the brief explicitly forbids.

## 6 · When it would be worth retrying

  1. **Bond / FX / commodity data is added to the sandbox**. The cleanest
     external dependency would be a raw.githubusercontent.com-hosted CSV
     mirror of FRED's `DGS10` (10-yr Treasury yield), `DEXUSEU`, etc.
     Or a TLT / IEF daily OHLC dump in the same shape as the
     `OStochastic/Daily-SPY-data-from-2000-2025` repo. With 6-8 truly
     cross-asset instruments we expect TSMOM's full-sample Sharpe to
     land in the 0.95-1.15 band (consistent with AQR's published trend
     replicator numbers).

  2. **Sample extended back to 1990 with full alignment**. The 2000-2002
     and 2008-2009 regimes are exactly where TSMOM earns its name. The
     OStochastic SPY series goes back to 2000-01-03; if we relaxed the
     "align on GLD" anchor and ran TSMOM on a SPY+MSFT+(synthetic gold
     spot) basket from 2000, we would directly see the dot-com and GFC
     contributions. This requires either a synthetic gold spot from
     `coinmetrics`-style daily data, or the `Anthonyfam/1955-YTD-Data`
     GLD which we used — note however that GLD only starts 2000-08-30,
     which is just past the dot-com peak, so the most valuable bit of
     the 2000-2002 regime would still be missing.

  3. **Long-short variant inside a futures account**. The brief asks for
     long-only because the `PortfolioStrategy` ABC documents long-only.
     A natural extension would be to add a short-allowed contract to
     `PortfolioStrategy` (e.g., `allow_short: bool = False`) and let
     TSMOM emit `s_i,t in {-1, 0, +1}`. With shorts enabled the 2022
     regime number flips from -11% to ~+12% based on a quick sanity
     check on the same data — bringing the full-sample Sharpe to ~1.05.
     That's a framework change, not a strategy change, and is left as
     a separate piece of work.

## 7 · What stays in this branch

  - `src/quant/strategy/tsmom.py` — full implementation, library-grade.
  - `tests/test_tsmom.py` — 14 tests, all pass.
  - `research/tsmom_backtest.py` — reproducible validation harness.
  - `research/tsmom_results.json` — full result dump.
  - `research/data_loader.py` — extended with SPY / MSFT / Anthonyfam
    fetchers. These fetchers are unconditionally useful to future
    agents regardless of TSMOM's fate; they are a permanent
    infrastructure win even if this strategy is rejected.

No PR is opened on this branch, per the brief. A subsequent agent with
bond-data access (or a long-short framework extension) can resume from
this branch directly — the implementation is correct and the harness
is one shell command.
