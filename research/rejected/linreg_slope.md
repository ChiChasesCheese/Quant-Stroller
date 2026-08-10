# REJECTED — Linear regression slope (LRS) trend rule, 8 markets x 4 frequencies

**Date:** 2026-08-10   **Ticket:** none (bd unavailable in this cloud clone; family logged in the ledger)
**Script:** `research/linreg_slope_e2e.py` (+ receipt `research/logs/linreg_slope_matrix_sign_yahoo.json`)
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

---

## Round 2 (2026-08-10, same day) — the note's ACTUAL rule, and a stricter benchmark

Fetching the source note showed the circulating rule is **not** the sign rule tested above. It is
**breakout-confirmed**: a slope flip only *arms* a level (`HH`/`LL` = the max/min of the two most
recent closes) and the position opens when price **breaks** it; the opposite break closes the long
and opens the short in one move. Implemented as `quant.alpha.linreg_slope.slope_breakout_state`
(and `LinregSlopeStrategy(confirm="breakout")`), run over the identical grid, same family, charged
on top: `linreg_slope` now has **86 ledger rows, cumulative `n_trials` = 188**.

Two methodology fixes went in with it, both of which make the verdict *harder* to reach, not easier:

1. **The benchmark is now measured on the scored window.** The strategy headline is the purged/embargo
   OOS series (back half of the panel); scoring equal-weight buy-and-hold over the *full* panel
   compared two different periods, and in equities the back half is the stronger one. Aligned, the
   yardstick rises — US index ETFs daily buy-and-hold went 0.64 → **0.86**.
2. **Max drawdown of the benchmark is reported too**, because Sharpe alone cannot test what a trend
   rule actually claims (less drawdown for some of the return).

### Result — the confirmation is real, and it is not enough

| bar | sign median | breakout median | sign turnover/yr | breakout turnover/yr |
|---|---|---|---|---|
| 1h | −4.57 | −3.68 | ~178x | ~123x |
| 1d | −0.18 | −0.11 | ~25x | ~17x |
| 1w | +0.10 | +0.01 | ~5x | ~3x |
| 1mo | +0.34 | +0.30 | ~1x | ~1x |

Turnover falls ~30% at every frequency, positive cells go 10/31 → 12/31, the best cell goes
+0.83 → **+1.13**. And still: **0 of 32 cells PASS**, and against the OOS-aligned benchmark
**sign beats it in 0 of 31 cells, breakout in exactly 1** — `crypto@1w` (0.82 vs 0.70), which is
also the only cell whose data FAILs the `data_quality` gate.

### Where the breakout variant does earn something: drawdown, on a monthly clock

| monthly cell | strategy Sharpe | buy-and-hold | strategy maxDD | buy-and-hold maxDD |
|---|---|---|---|---|
| bonds | +0.30 | +0.35 | **−7.4%** | −20.5% |
| US single names | +1.13 | +1.35 | **−12.4%** | −17.9% |
| US sectors | +0.77 | +1.00 | **−15.9%** | −23.3% |
| US index ETFs | +0.68 | +0.95 | −31.4% | −24.6% |

Halved drawdown is real. It still buys no Sharpe advantage anywhere, and at cumulative
`n_trials` = 188 nothing clears the DSR bar.

### Two findings that survive both variants

- **Hourly is anti-predictive, not merely expensive.** Zero-cost arm: sign **−0.87**, breakout
  **−1.23** (before any fee). Costs then take them to −3.06 / −2.96.
- **The window answer inverts, and the popular value is on the wrong end.** Charged sweep on US
  index ETFs daily: for `breakout` the best window is the LONGEST tested (120 → **+0.43**, 60 →
  +0.14) and the popular **20 is the worst of six (−0.23)**. PBO 0.30 (`pbo_interpretable=False`,
  6 grid points), plateau gate `warn`. The confirmed rule wants a slow clock — which is what the
  1–12 month trend literature says, and the opposite of what the note's parameter gives it.

### Reproducing / running it on the SOT

Windows are pinned to `ASOF` (not wall clock), so a rerun is the same experiment and, with a warm
cache, needs no network. The fornax version:

    scripts/fornax 'uv run python research/linreg_slope_e2e.py --variant breakout --source raw'

`RawSource` is a **daily EOD zone**, so `--source raw` drops the 1h row (and says so). The two
vendors keep **separate bar caches** — sharing one would let a `--source raw` run serve cached
Yahoo bars for every symbol already present, which is how a "SOT rerun" silently becomes a blend.
