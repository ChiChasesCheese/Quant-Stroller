# VRP timing (Bollerslev-Tauchen-Zhou variance risk premium) — REJECTED

**Branch:** `agent/research-2026-06-28-vrp-timing`
**Date:** 2026-06-28
**Verdict:** REJECTED — fails (I)+(II) under the tightened acceptance rules.
**Family:** equity timing via vol-related signal (same family as already-REJECTED
vol-managed PR #45 / #28).

## Topic + motive

Picked from `research/BACKLOG.md` ` ## TODO P0 → C2 · 方差风险溢价(VRP)择时`.
The mechanism (Bollerslev, Tauchen & Zhou, *Review of Financial Studies* 2009):
the difference IV² − RV² between option-implied and realized variance has a
positive forward-return regression coefficient onto equity returns. The
proposal: long broad-market ETFs (SPY / QQQ / IWM / DIA) when the 21-day
smoothed VRP is above zero, else flat.

It is a real anomaly with a clean payer-side story (variance buyers chronically
overpay), and the VIX is genuinely new to the repo (no strategy currently
trades on VIX-derived signals). On paper it ticks the BACKLOG's "data ready,
mechanism clear, opens new asset class" boxes.

## What I tried

**Symbols:** SPY, QQQ, IWM, DIA — the canonical broad-US-equity ETF basket.
**Range:** 2005-01-03 → 2026-06-26 (~21.5 years; 5,404 daily bars per ETF).
**VIX:** `datasets/finance-vix/master/data/vix-daily.csv` (1990 → 2026-06-26).
**Signal:** literature default — `rv_window=21`, `smooth_window=21`,
threshold `0.0`. One-bar shift on the smoothed VRP.
**Cost:** 5 bps each side (US baseline) and 10 bps each side (2× stress).
**Engine:** custom causal close-to-close backtester (see `research/vrp_e2e.py`)
to keep the per-cell cost low. Identical fill semantics to the project's
shared harnesses (state at t executes at close of t+1).

Code lives in `src/quant/alpha/variance_premium.py` (factor) and
`src/quant/strategy/vrp_timing.py` (strategy). Tests in
`tests/test_vrp_timing.py` cover dtype/shape, NaN handling, hand-reference
arithmetic, and truncation-invariance no-lookahead. They all pass.

## Headline numbers (basket, 5 bps each side)

| metric | value |
|---|---|
| full-sample basket Sharpe | **+0.51** |
| full-sample basket CAGR | +6.20% |
| full-sample basket MaxDD | **-34.71%** (over the 30% gate) |
| 70/30 OOS basket Sharpe | **+0.33** |
| 5-fold mean Sharpe | +0.63 |
| 5-fold worst-fold Sharpe | +0.17 |
| 5-fold best-fold Sharpe | +1.64 |

70/30 cut date 2020-01-13.

5-fold expanding walk-forward (each fold ~2.5 years, 40%-of-data minimum train):

| fold | start | end | Sharpe | CAGR | MaxDD |
|---|---|---|---|---|---|
| 1 | 2013-08 | 2016-03 | 0.27 | +2.5% | -15.2% |
| 2 | 2016-03 | 2018-09 | 1.64 | +14.5% | -9.5% |
| 3 | 2018-09 | 2021-04 | 0.17 | +1.4% | -33.5% |
| 4 | 2021-04 | 2023-11 | 0.24 | +2.2% | -15.5% |
| 5 | 2023-11 | 2026-06 | 0.82 | +8.6% | -13.5% |

## Why this fails (I)+(II)

### Criterion (I-1): basket OOS Sharpe ≥ 1.0 — FAIL
70/30 OOS Sharpe is **0.33**, less than a third of the bar. The 5-fold mean
(0.63) and worst-fold (0.17) are both well below 1.0, and the worst-fold sits
only marginally above zero. Full-sample MaxDD is **-34.7%**, over the 30% gate.

### Criterion (I-2): OOS Sharpe ≥ 0.5 AND |corr| < 0.4 — FAIL
70/30 OOS Sharpe (0.33) is below the 0.5 floor *and* the correlation matrix
on the SPY panel shows:

|  | SmaCrossover | BBReversion | SPY-BuyHold |
|---|---|---|---|
| VRPTiming | **0.63** | **0.51** | **0.85** |

The 0.85 correlation with buy-and-hold makes the mechanical reason obvious:
VRP timing is, structurally, a long-equity book with a sometimes-flat filter.
Whenever the strategy is on (which is most of the time, because the average
VRP is positive), its returns are just SPY's returns. That isn't a
diversifier; it's a slightly-watered-down beta book.

### Gate (II — crisis defense): claimed but FAILS empirically
The literature suggests vol-related signals like VRP should *protect* in
risk-off regimes. The opposite is observed:

| regime | Sharpe | MaxDD |
|---|---|---|
| 2008 GFC | **-1.05** | -19.1% |
| 2020 COVID & rebound | **-0.41** | -33.5% |
| 2022 bear | **-0.45** | -14.8% |
| 2018 vol spike | +0.14 | -10.6% |

Three of the four "stress" windows are *negative*. Mechanism: at crisis onset
VIX gaps up faster than realized vol (because RV is a trailing 21-day mean),
so the signal `IV² − RV²` actually **prints a large positive number** right
as the equity crash starts. The strategy reads this as "vol premium is wide,
go long" and rides the drawdown. By the time RV catches up and the signal
flips, the worst of the drawdown is done.

This is the same fault mode that killed PR #45 (vol-managed):
> "OOS 优势全来自降 MaxDD（CAGR 反而略低），2008 GFC（−1.50 vs −0.96）
> 和 2022（−1.23 vs −0.80）实测比买入持有更差" — `research/BACKLOG.md`

VRP isn't *naive* vol scaling, but in this single-asset overlay form it
inherits the same lag pathology.

### Gate (II — 2× cost): survives
Headline numbers are essentially unchanged at 10 bps (70/30 OOS 0.32,
worst-fold 0.16, basket Sharpe 0.50). Cost is not the constraint; the
signal just isn't strong enough.

### Gate (II — multiple testing): clean reporting
One literature-default configuration was the headline; the 3×3 grid was
shown for sensitivity, not as a search. Best grid cell (rv=10, smooth=10)
hits 0.78 — still well below the 1.0 bar and obtained on the in-sample
full panel, so worthless for headline. Effective trials ≈ 1.

## When might this be worth revisiting

A future agent could legitimately retry VRP if and only if it brings a new
mechanism that addresses the crisis-onset failure mode above:

1. **VRP term-structure tilt** (VIX vs VXV / VIX9D). The signal direction
   flips during early stress because the contango of the VIX curve breaks
   *before* spot VIX peaks. C9 in the BACKLOG is the sibling lead.
2. **Short-VIX / long-vega overlay** on the VRP signal — make the
   diversifying leg *explicit* rather than relying on equity-cash switching.
   Requires a VIX-futures-tradeable asset (VXX / SVXY) and a long-short
   engine.
3. **Two-state signal**: distinguish "wide positive VRP from crisis onset"
   (RV about to spike, get OUT) from "wide positive VRP from low realized"
   (calm regime, stay LONG). Would need a forward-looking vol-of-vol or
   skew input and a much more careful causality story.

In its simple Bollerslev-Tauchen-Zhou-on-SPY single-asset overlay form,
this is a long-equity book in disguise and not a useful addition to the
repo's existing twelve long-biased strategies.

## Artifacts left on this branch (no PR)

- `src/quant/alpha/variance_premium.py` — VRPFactor (kept; useful primitive)
- `src/quant/strategy/vrp_timing.py` — VRPTiming strategy
- `tests/test_vrp_timing.py` — 15 passing tests
- `research/vrp_e2e.py` — full backtest harness with all tables shown above
- `research/rejected/vrp_timing.md` — this note
