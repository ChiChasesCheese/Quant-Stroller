# REJECTED — Linear regression slope (LRS) trend rule, 8 markets x 4 frequencies

**Date:** 2026-08-10   **Ticket:** none (bd unavailable in this cloud clone; family logged in the ledger)
**Script:** `research/linreg_slope_e2e.py` (+ receipt `research/logs/linreg_slope_matrix.json`)
**Family:** `linreg_slope` — 46 ledger rows, cumulative charged `n_trials` = **114**
**Verdict:** **REJECT, unanimous.** 32 pre-registered cells, **0 PASS**; of the 31 that ran,
**0 beat equal-weight buy-and-hold of their own basket**. This is not a weak lead — the rule loses
to owning the basket even with fees switched off.

## What we tried

The retail-famous rule (TA-Lib `LINEARREG_SLOPE(close, 20)`): fit an OLS line through the last N
closes, hold long while the slope is positive, short (or flatten) while it is negative. The claim
circulates as a single-instrument, single-frequency, single-window chart — three degrees of freedom
that will produce a good-looking curve on their own. So the same rule, unchanged, was run across a
grid declared before any result was read:

- **8 asset-class buckets** — US index ETFs / US sectors / US large-cap single names / intl equity /
  bonds / commodities / G10 FX / crypto. Cross-sectional baskets, never a hand-picked name
  (a single-name OOS Sharpe is selection bias, and `audit_universe` says so).
- **4 bar frequencies** — 1h (Yahoo's ~730-day depth cap), 1d, 1w (each ~20y), 1mo (resampled from
  daily). Annualization read off the bars themselves, not hardcoded 252.
- **Window fixed at 20** for the matrix, so the matrix could not quietly become a window search;
  the window grid {5,10,20,40,60,120} was run separately as a charged `sweep_and_pbo`.
- Every cell through `run_experiment`: purged/embargo 5-fold, truncation-invariance, `conservative`
  cost scenario per market, cumulative-family DSR.
- `crypto@1mo` (144 monthly bars) was **skipped as too short before it ran**, not dropped after.

## Result — the frequency axis is monotone, but what decreases is the damage

| bar | median Sharpe | range | turnover/yr | cells beating buy-and-hold |
|---|---|---|---|---|
| 1h | **−4.56** | −8.02 … −1.19 | ~178x | 0 / 8 |
| 1d | **−0.18** | −0.41 … −0.01 | ~25x | 0 / 8 |
| 1w | **+0.10** | −0.55 … +0.55 | ~5x | 0 / 8 |
| 1mo | **+0.34** | −0.22 … +0.83 | ~1x | 0 / 7 |

10 of 31 cells have a positive Sharpe; **zero** clear their own basket's buy-and-hold. The best cell
(US single names, monthly, **+0.83**) sits against a buy-and-hold of **+1.18**.

## Why — two different deaths, and the zero-cost arm separates them

| cell | gross (fees off) | net (conservative) | cost drag |
|---|---|---|---|
| US index ETFs @1d | **+0.11** | −0.01 | −0.12 |
| crypto @1d | **+0.11** | −0.02 | −0.13 |
| US index ETFs @1h | **−0.87** | −3.06 | −2.19 |

- **Daily**: the signal is real but tiny (+0.11 gross) and the bill is exactly its size. A cost
  problem in the strict sense.
- **Hourly**: the signal is **negative before any cost** (−0.87). At that horizon the slope sign is
  anti-predictive — mean reversion dominates — and the ~178x/yr turnover then multiplies the loss.
  This matches the mechanism: the trend story (disposition effect, order-splitting, forced
  de-risking) lives on a 1–12 month clock, not an hourly one.

## Why — and it is not the window, the direction, or the R² filter

- **Window sweep** (US index ETFs, daily; `n_trials` = grid size, charged): −0.60 / −0.41 / **−0.014**
  / −0.06 / −0.09 / −0.08 for {5,10,20,40,60,120}. All six negative; the pre-registered 20 happens to
  be the best, where "best" means closest to zero. PBO 0.86, flagged `pbo_interpretable=False`
  because no grid point is positive — it says the ranking is noise, nothing more.
- **Long-only looks like a rescue and is not**: US daily goes −0.01 → **+0.49**, but buy-and-hold of
  the same basket is **+0.64** over the same bars. The improvement is long beta, not the slope.
- **R² fit-quality filter has no stable sign**: US daily long-only 0.49 → 0.19 (hurts), crypto daily
  long-only 0.29 → 0.42 (helps). A filter that flips sign across markets is noise, not a mechanism.
- Win rate 0.28–0.44 (0.44–0.65 monthly) — the standard trend shape of many small losses and a few
  big wins. The wins here are not big enough.

## Data caveats (recorded, not swept under)

- **G10 FX daily (Yahoo) FAILs `ohlc_sanity`**: 258 of 5471 bars have a close outside that bar's
  [low, high] (median deviation 1.2 bp, max 47 bp; `high < low` count is 0). Only `close` is consumed
  here and the close series itself passes `data_quality`, but **these bars must not be used for
  anything touching H/L** (intrabar stops, ATR, fill assumptions). FX is negative at all four
  frequencies regardless, so this changes no conclusion.
- **Vendor is Yahoo v8, not the repo SOT.** fornax raw is unreachable off-host and this container's
  EODHD key is rate-limited (HTTP 401), so `YahooChartSource` is passed explicitly at the call site
  rather than defaulted. Daily/weekly prices are dividend-adjusted (total return).
- `crypto@1w` additionally trips the `data_quality` gate (a >100% weekly move in the alt names).

## What would have to change to reopen this

Not "more data" and not "a better window" — the zero-cost arm already refutes both. A reopen needs a
**different mechanism**, e.g. the slope as a *risk switch* (position sizing / regime filter) rather
than a direction signal, or moved to a monthly clock and merged into the existing
[cross-asset time-series momentum](../../docs/ideas/cross-asset-trend.md) family. Whatever it is, the
cumulative `n_trials` continues from **114** — it does not reset.
