# VRP timing on equities + FX — REJECTED

**Branch**: `agent/research-2026-06-24-vrp-timing`
**Selection from BACKLOG**: P0 candidate C2 (Variance Risk Premium directional timing)
**Verdict**: fails criterion (I) on the tightened acceptance bar. Real and replicable defensive
alpha in the 2008 GFC sleeve, but standalone basket OOS Sharpe ≈ 0.25 mean / −0.24 worst-fold;
correlation 0.83 with SPX buy-and-hold — not a clean diversifier either.

## What was tried

Implementation that landed (kept on the branch for reuse by future composite agents):

| Module                                 | Role                                                                 |
|----------------------------------------|----------------------------------------------------------------------|
| `src/quant/alpha/vrp.py`               | `VRPFactor`: IV² − trailing RV, both strictly causal.                |
| `src/quant/strategy/vrp_timing.py`     | `VRPTimingStrategy`: long when VRP_{t-1} exceeds (rolling-quantile) threshold, flat otherwise. |
| `tests/test_vrp.py`                    | 13 tests incl. construction, dtype, NaN, math-vs-hand, lookahead truncation invariance. |
| `research/data_loader.py`              | Added `fetch_sp500`, `fetch_fx`, `merge_with_vix` against the three reachable raw.githubusercontent mirrors. |
| `research/vrp_backtest.py`             | Full validation harness: per-asset 70/30 + 5-fold expanding, basket aggregation, 2× cost rerun, parameter neighborhood, regime decomposition. |

Universe (intentionally satisfies "≥2 traditional market instruments", and crypto kept
strictly as cross-validation per BACKLOG discipline):

- SPX (vijinho/sp500 daily OHLCV, 1990-01-02 → 2018-12-21, n = 7298 bars after VIX inner-join)
- EUR/USD (datasets/exchange-rates, ~1999 → 2026, close-only, n = 6937)
- JPY/USD inverse (~1990 → 2026, n = 9210)
- GBP/USD (~1990 → 2026, n = 9210)
- BTC, ETH (coinmetrics, 2018 → 2026, cross-validation only)

Costs: 5 bps round-trip on equities, 2 bps on FX, 10 bps on crypto. Re-run at 2× cost as a
robustness gate.

Base parameters: `rv_window=21`, quantile threshold = 0.25 of trailing 252-day VRP — i.e.
flat in the worst quartile, long otherwise.

## Headline numbers (basket OOS, equal-weighted across 4 traditional underlyings)

| Metric                                                 | Value      |
|--------------------------------------------------------|-----------:|
| 5-fold OOS Sharpe — mean                               | **+0.25**  |
| 5-fold OOS Sharpe — worst fold                         | **−0.24**  |
| Full-sample basket Sharpe (1× cost)                    | +0.39      |
| Full-sample basket Sharpe (2× cost)                    | +0.39      |
| Full-sample basket MaxDD                               | −16.2%     |
| Buy-and-hold basket Sharpe                             | +0.29      |
| Buy-and-hold basket MaxDD                              | −25.5%     |
| Corr(VRP_basket, SPX_bh) on daily returns              | **0.828**  |
| Corr(VRP_basket, SMA200_SPX) on daily returns          | 0.544      |
| Parameter neighborhood — max OOS Sharpe deviation      | 20.1%      |

### Per-fold OOS table (basket, 1× cost)

| Fold | Window                  | Sharpe | CAGR   | MaxDD  |
|-----:|-------------------------|-------:|-------:|-------:|
| 1    | 2000-10-30 → 2005-11-23 | −0.24  | −1.0%  | −14.7% |
| 2    | 2005-11-25 → 2010-12-17 | +0.56  | +2.7%  |  −7.7% |
| 3    | 2010-12-20 → 2016-01-13 | +0.31  | +1.0%  |  −5.5% |
| 4    | 2016-01-14 → 2021-03-08 | +0.61  | +1.2%  |  −3.1% |
| 5    | 2021-03-09 → 2026-06-18 |  0.00  |  0.0%  |   0.0% |

(Fold 5 is 0 because the SPX leg ends in 2018 and the surviving FX legs deliver no VRP edge —
the basket collapses to "FX with US-VIX signal," which is dead. See FX-leg discussion below.)

### Same table at 2× cost — robustness gate

| Fold | Sharpe |
|-----:|-------:|
| 1    | −0.31  |
| 2    | +0.50  |
| 3    | +0.21  |
| 4    | +0.53  |
| 5    |  0.00  |

Cost robustness is fine in absolute terms (margin doesn't vanish), but the headline is already
below threshold at 1× cost so doubling cost is not the binding constraint.

## SPX-only single-asset slice (the part with real signal)

If we drop the FX legs and re-treat SPX alone, the strategy looks meaningfully better — but
that's exactly the "single-asset cherry-pick" the new acceptance rules forbid as a headline:

| Param config (`rv_window / quantile / thr_w`) | Mean 5-fold OOS | Min 5-fold OOS | Full Sharpe | Full MaxDD |
|-----------------------------------------------|----------------:|---------------:|------------:|-----------:|
| 21 / 0.25 / 252 (base)                        | +0.41           | −0.09          | +0.44       | −52.8%     |
| 10 / 0.25 / 252                               | +0.35           | −0.18          | +0.49       | −46.2%     |
| 42 / 0.25 / 252                               | +0.41           | −0.18          | +0.43       | −47.7%     |
| 21 / 0.10 / 252                               | +0.45           | −0.06          | +0.52       | −54.2%     |
| 21 / 0.40 / 252                               | +0.33           | −0.09          | +0.43       | −46.8%     |
| 21 / 0.25 / 126                               | +0.43           | +0.06          | +0.43       | −49.6%     |
| 21 / 0.25 / 504                               | +0.42           | −0.09          | +0.45       | −52.0%     |

Buy-and-hold SPX over the same 1990-2018 window: Sharpe = +0.46, MaxDD = −56.8%. So
**VRP-timed SPX is essentially tied with buy-and-hold on Sharpe**, with a modest MaxDD
improvement (−52.8% vs −56.8%). Even the best-tuning corner (rv=21, q=0.10) hits 0.45 mean
5-fold OOS — still less than half the criterion-(I)1 threshold of 1.0.

## Where the strategy *does* work — regime decomposition

| Regime (SPX leg)            | VRP Sharpe | VRP CAGR | VRP MaxDD | BH Sharpe | BH CAGR  | BH MaxDD |
|-----------------------------|-----------:|---------:|----------:|----------:|---------:|---------:|
| 1990-1999 (pre-dotcom)      | +0.95      | +10.6%   | −17.9%    | +1.07     | +15.0%   | −19.9%   |
| 2000-2002 dot-com bust      | **−0.98**  | −18.9%   | −49.7%    | −0.62     | −15.7%   | −49.1%   |
| 2003-2007 recovery          | +0.83      | +9.4%    | −14.1%    | +0.84     | +10.8%   | −14.1%   |
| **2008-2009 GFC**           | **+0.61**  | **+13.7%** | **−28.5%** | **−0.22** | **−12.8%** | **−53.3%** |
| 2010-2015                   | +0.39      | +4.6%    | −21.0%    | +0.72     | +10.6%   | −19.4%   |
| 2016-2018                   | +0.57      | +5.7%    | −12.0%    | +0.51     | +5.8%    | −17.5%   |

The 2008 GFC sleeve is real and material: **+26.5 percentage points of annualized alpha and
~25pp of MaxDD shaved during the worst equity drawdown in the sample**. This is the
mechanism (VRP collapse → flat → re-enter when wedge re-opens) doing what the literature
predicts.

But the same lens shows the strategy *underperforms* in the 2000-2002 dot-com bust (slower,
grinding bear with smaller vol spikes) and in the trending 2010-2015 sleeve (the bottom-
quartile gate flushes some good ride). The all-regime average is therefore a near-wash
with the underlying.

## Why each acceptance criterion fails

- **(I)1 — independent alpha**: basket mean OOS Sharpe = 0.25 (need ≥1.0); worst-fold = −0.24
  (need ≥0). Even on the best SPX-only configuration, mean OOS Sharpe is 0.45, well below
  threshold. **Fails by a wide margin.**
- **(I)2 — true diversifier**: basket OOS Sharpe = 0.25 (need ≥0.5). Corr vs SPX_bh = 0.83
  (need <0.4). **Fails on both legs.** This is structurally inevitable: a "long-or-flat
  US equity index" overlay is by construction high-beta to US equity.

## What killed the FX legs

Mechanistically the same VRP signal applied to EUR/JPY/GBP currencies vs USD does ~nothing
(all three FX legs deliver full-sample Sharpe between −0.17 and −0.19, 5-fold means −0.09 to
−0.10). The reason is straightforward: VIX is a US-equity-volatility gauge. The literature
*does* document that US VRP forecasts international equity returns (Bollerslev-Marrone-Xu-
Zhou 2014) but that paper studies *equity* indices abroad, not FX. There is no theoretical
or empirical reason to expect SPX VRP to time EUR/USD. Including FX in the basket was
intentional (the rules require ≥2 traditional underlyings), but it dilutes rather than
diversifies — the realized correlation between VRP_basket and EUR_bh is 0.03, i.e. the FX
legs add noise without alpha.

## Crypto cross-validation (robustness only — never headline)

| Asset | Full Sharpe (VRP) | BH Sharpe | 5-fold mean OOS | 5-fold min OOS |
|-------|------------------:|----------:|----------------:|---------------:|
| BTC   | +0.84             | +1.43     | +0.91           | +0.28          |
| ETH   | +0.87             | +1.16     | +0.53           | −1.01          |

VRP timing on crypto looks superficially decent but is below buy-and-hold and the ETH
worst-fold is catastrophic (−1.01). This is exactly the "survivorship-bias-on-a-rocketship"
trap the task warns about for crypto-only validation. It does *not* rescue the strategy.

## When this is worth revisiting

The 2008 GFC result is real and the mechanism is well-documented. Three productive future
angles, none of which fit a 12-hour solo strategy ship:

1. **VRP as a crisis-filter overlay, not a standalone strategy.** Gate a *composite* of
   procyclical strategies (the existing book) on `VRP_{t-1} > 0` — let the underlying do its
   thing in normal markets, but tighten exposure when the wedge collapses. The 2008 numbers
   suggest this would deliver real DD reduction at trivial cost to the alpha in trending
   regimes. This would land as `regime`-style ensemble plumbing, not a new
   `Strategy`. Probably worth a future task entry under "overlays / composites" if the
   BACKLOG grows one.

2. **True VRP harvest = SELL vol, don't time the underlying.** The literature edge is in
   *writing* options/variance swaps (collecting the wedge as a fee), not timing the index
   from it. That needs option chain data or a VIX-futures term structure, neither of which
   is on the current allowlist. C9 in `research/SCOUT_INBOX.md` is the natural successor.

3. **Pair VRP with a SHORT leg.** When VRP turns *very* negative (RV >> IV², which is
   itself unusual), the literature says forward equity returns are sharply negative. A
   symmetric long/short rule could add edge, but needs (a) the LongShortEngine that's
   listed as infrastructure-TODO in the BACKLOG, and (b) careful guards against shorting
   into a vol-spike short squeeze.

## What stays on the branch

All implementation files (factor, strategy, tests, harness, data loader, this note) stay
committed on `agent/research-2026-06-24-vrp-timing` so any future composite/overlay work can
import `VRPFactor` directly without re-deriving the math or the data plumbing. The tests
are green and `VRPFactor` itself is correct and reusable.

## Numbers reproducibility

The full numeric report is in `research/vrp_report.json` (single file, 1500 lines), generated
by `uv run python research/vrp_backtest.py`. The S&P / VIX / FX CSVs are cached under
`research/data/` and `data/raw/` after the first run.
