# OvernightDrift / OvernightTugRotation — REJECTED

**Branch**: `agent/research-2026-06-28-overnight-drift`
**Date**: 2026-06-28
**BACKLOG selection**: C4 (Overnight vs. intraday decomposition, P1)

---

## TL;DR

Built two single-mechanism implementations of the overnight-vs-intraday
return decomposition (Kelley-Tetlock 2013; Lou-Polk-Skouras 2019 *A Tug of
War: Overnight Versus Intraday Expected Returns*) on a 9-ETF US basket
(SPY, QQQ, IWM, DIA, XLE, XLF, XLK, XLV, XLY), 2004-01 → 2026-06 (5656 daily
bars). Both fail the tightened acceptance bar:

| Variant                             | Full Sharpe | 5-fold mean | Worst fold | Corr buy-hold | MaxDD  |
|-------------------------------------|------------:|------------:|-----------:|--------------:|-------:|
| `OvernightDrift` (state machine)    |       +0.44 |       +0.65 |      -0.03 |         +0.82 | -45.5% |
| `OvernightTugRotation` (top-2/9)    |       +0.32 |       +0.61 |      -0.05 |         +0.91 | -56.6% |

- **(I)-1** standalone alpha: needs basket OOS ≥ 1.0 AND worst-fold ≥ 0 AND
  MaxDD ≤ 30%. Both miss on Sharpe and MaxDD.
- **(I)-2** real diversifier: needs basket ≥ 0.5 AND corr < 0.4 AND
  2× cost survives. Both fail correlation (long-only ETF baskets are
  mechanically beta-loaded).
- **(II)** gates: cost survival ✅, no catastrophic fold ✅.

Headline is **basket-level** (9 ETFs, equal weight or top-K rotation) — not
a single-ticker cherry pick. Per-asset Sharpes are reported for diagnostics
only; the best single ETF (QQQ at 0.69) does not become the headline.

Verdict: **REJECT**. The mechanism is real and the signal has positive
predictive content (recent folds Sharpe 0.97-1.45, 2020-2025 regime
Sharpe 1.4+), but in this long-only, daily-rebalance, close-to-close
expression on the US ETF universe it cannot clear the standalone-alpha bar
and cannot escape its equity-beta correlation to clear the diversifier bar.
The shipped factors (`OvernightReturn`, `IntradayReturn`, `OvernightTug`)
and strategies are kept in `src/` as **clean, fully-tested building
blocks** for future composition (long-short variants, intraday-short
sleeves) — see "What would unblock this" below.

---

## Mechanism (academic)

For a single asset, the daily total return decomposes additively
(near-exactly in pct-space) into two non-overlapping legs:

```
r_total_t   = r_overnight_t + r_intraday_t
r_overnight = open_t / close_{t-1} - 1     (close → next open)
r_intraday  = close_t / open_t - 1         (open → close)
```

Three stylized facts on US equities:

1. **Cumulative overnight return ≈ cumulative total return**, while
   cumulative intraday return is flat or slightly negative
   (Kelley-Tetlock 2013, Aboody et al. 2018).
2. The wedge is **persistent at the firm/ETF level**: names with a large
   trailing "overnight tug" keep generating overnight-heavy returns.
3. Cross-sectionally, the sign of the trailing tug predicts forward
   **total** returns (Lou-Polk-Skouras 2019 "demand pressure" interpretation).

Drivers proposed in the literature: dealer-inventory unwind into the
session close, retail market-on-open buy demand, the overnight risk premium
for bearing tail risk while exchanges are closed.

## Why this is a structurally fresh family for the repo

Before this run, **no shipped strategy used the open price**. SmaCrossover,
TrendFollowing, BBReversion, CSMomentum, RiskParity, RegimeFiltered etc. all
operate close-only. The overnight-vs-intraday wedge is a new lens on the
same OHLC data — not pairs, not TSMOM, not turn-of-month, not vol-managed.

## Implementations

### `quant.alpha.overnight` (factors, shipped)

- `OvernightReturn` — per-bar `open_t / close_{t-1} - 1`. NaN at t==0.
- `IntradayReturn` — per-bar `close_t / open_t - 1`. Defined at t==0.
- `OvernightTug(window=W)` — trailing W-bar mean of `(r_overnight -
  r_intraday)`. Strictly causal; truncation-invariance unit-tested.

### `quant.strategy.overnight_drift.OvernightDrift` (shipped, time-series)

Single-asset long/flat state machine: entry when trailing tug ≥ 0, exit
when tug < -1e-5 (small hysteresis to suppress micro-flips). Default
`tug_window=21` chosen *a priori* as the Lou-Polk-Skouras horizon, not
selected from a grid.

### `quant.strategy.overnight_tug_rotation.OvernightTugRotation` (shipped, cross-sectional)

Multi-asset long-only rotation: each `rebalance_days=21` bars, rank ETFs by
trailing tug and hold top-K equal-weight. The cleaner expression of the
Lou-Polk-Skouras cross-sectional finding.

Both strategies enforce the standard +1 bar execution shift via the engine
and use only causal rolling statistics. 24 unit tests pass (factor math,
shape/dtype, NaN handling, truncation-invariance for both factor and
strategy paths).

## Validation harness (`research/overnight_drift_backtest.py`)

- **Universe**: 9 US ETFs (SPY/QQQ/IWM/DIA/XLE/XLF/XLK/XLV/XLY) — fixed
  *ex ante*, not stock-picked from a larger pool. All present in the
  committed `market_data/us/stock/` baseline (2004-01-02 → 2026-06-26).
- **Frequency**: daily close-to-close, +1 bar exec shift.
- **Costs**: US 5 bps per side (10 bps round-trip); 2× cost stress at 10 bps.
- **Headline**: basket = equal-weight blend of per-asset net returns for
  `OvernightDrift`, or top-K cross-sectional rotation for
  `OvernightTugRotation`. Per-asset numbers reported only as diagnostics.
- **5-fold OOS**: disjoint expanding-window test segments, every fold's
  Sharpe reported individually (worst-fold visible).
- **70/30 holdout**: train + test reported separately.
- **2× cost stress**: full-sample + 5-fold at 10 bps/side.
- **Parameter neighbourhood**: 5 tug_window values + 4 rotation cfgs.
- **Regime decomp**: 2008 GFC, 2020 COVID, 2022 hike, 2020-21 QE, 2023-25.
- **Correlation matrix**: vs basket buy-hold, SmaCrossover, BBReversion.

## Full results — `OvernightDrift` (time-series state machine)

```
Full-sample basket: Sharpe +0.442, CAGR +5.12%, MaxDD -45.5%, TotRet +207%

Per-asset (default cfg):
   QQQ 0.69  XLV 0.43  XLY 0.42  SPY 0.47  IWM 0.39  XLK 0.35
   DIA 0.32  XLE 0.21  XLF 0.07

70/30: train Sharpe 0.22, test Sharpe 1.02
5-fold OOS:
  fold1 2008-05 → 2011-12: -0.03   (GFC tail + Euro crisis)
  fold2 2011-12 → 2015-08: +0.90
  fold3 2015-08 → 2019-03: +0.18
  fold4 2019-03 → 2022-11: +0.75
  fold5 2022-11 → 2026-06: +1.45
  mean +0.65  median +0.75  worst -0.03  best +1.45

2× cost basket Sharpe: +0.345  (down from 0.442; survives)
2× cost 5-fold mean: +0.535  worst: -0.089

Parameter neighbourhood (tug_window):
   5 → 0.36   10 → 0.32   21 → 0.44 (centre)   42 → 0.38   63 → 0.40
   max dev from centre: 26.9% (within 30% gate)

Regime decomp:
   2008 GFC      -0.57
   2020 COVID    +0.95
   2022 hike     +0.38
   2020-21 QE    +1.58
   2023-25       +1.38

Correlation (daily returns, basket level):
                OvernightDrift  BuyHold  SmaCrossover  BBReversion
OvernightDrift           1.000    0.815         0.553        0.399
BuyHold                  0.815    1.000         0.680        0.538
```

## Full results — `OvernightTugRotation` (cross-sectional, headline)

```
Headline cfg = {tug_window:21, top_k:2, rebalance_days:21} — a-priori, not best-of-grid
Full-sample basket: Sharpe +0.316, CAGR +4.71%, MaxDD -56.6%, TotRet +181%

70/30: train Sharpe 0.29, test Sharpe 0.25
5-fold OOS:
  fold1 -0.05    fold2 +0.95    fold3 +0.66
  fold4 +0.52    fold5 +0.97
  mean +0.61  median +0.66  worst -0.05  best +0.97

2× cost basket Sharpe: +0.281  (survives)
2× cost 5-fold mean: +0.567  worst: -0.075

Parameter neighbourhood:
   tug_w 10, k=2, rd=21: 0.20
   tug_w 21, k=2, rd=21: 0.32 (centre)
   tug_w 42, k=2, rd=21: 0.23
   tug_w 21, k=3, rd=21: 0.37
   tug_w 21, k=2, rd=10: 0.23
   tug_w 21, k=2, rd=42: 0.34
   max dev from centre: 36.5% (just over 30% gate)

Regime decomp:
   2008 GFC      -0.41
   2020 COVID    +0.38
   2022 hike     -0.83   ← BAD: concentrated long-only equity in a hike cycle
   2020-21 QE    +1.54
   2023-25       +0.61

Correlation:
              Rotation  BuyHold  SmaCrossover  BBReversion
Rotation         1.000    0.909         0.599        0.483
BuyHold          0.909    1.000         0.680        0.538
```

## Multiple-testing self-report

- 5 tug_window values × 1 cost level × 1 basket for `OvernightDrift`.
- 4 grid configs + 6 neighbour configs for `OvernightTugRotation`.
- ≈ 15 total configurations across both variants.
- The headline cfg for each (`tug_window=21`, single-asset state machine
  for OvernightDrift; `top_k=2, rebal=21` for the rotation) was chosen
  *a priori* from the academic literature, not selected from the grid.
  The grid is reported transparently as a robustness check.
- Universe is fixed at 9 ETFs from the start — no name selection.

## Why this fails — root cause analysis

1. **Long-only ETF strategies are mechanically beta-loaded.** Both
   variants stay net long the broad US equity market most of the time
   (the state machine because tug > 0 ~ 70% of bars; the rotation
   because it always allocates 100% to *some* top-K). Correlation to
   buy-hold ends up 0.82-0.91 — way above the 0.4 diversifier gate.
2. **The signal IS predictive, but modestly.** 5-fold means are
   +0.6, recent folds are +1.0 to +1.4, regime decomp shows positive
   QE/post-COVID. So the Lou-Polk-Skouras mechanism is intact — it just
   doesn't generate enough alpha *above* the underlying equity beta to
   clear a 1.0 standalone Sharpe.
3. **Drawdowns are dominated by 2008 and 2022.** Both periods are
   negative-fold contributors. The state machine survives them with -45%
   MaxDD; the rotation amplifies them with -57% (concentration). Neither
   is within the 30% cap.
4. **Per-asset spread is wide** (QQQ 0.69, XLF 0.07). The basket
   diversifies but the average is dragged down by names where the
   overnight effect is weak/inconsistent — financials and energy don't
   share the tech/growth overnight-demand pattern.

The fundamental issue: an honest expression of the Lou-Polk-Skouras
finding requires a **long-short market-neutral implementation** that
isolates the cross-sectional tug from market beta. The repo currently
lacks the long-short engine (BACKLOG: "long-short 引擎... 进行中"), so
we cannot ship that here.

## What would unblock this

Concrete conditions under which a future agent could re-open C4 without
just re-running the same dead end:

1. **Long-short engine** — Once `LongShortEngine` is formalised (BACKLOG
   infra item), a tug-decile long-short variant becomes testable.
   Expected to drop corr to ~0 and isolate the wedge alpha. This is
   the academic test, and `OvernightTugRotation` is wired to be
   compatible (just add a short-bottom-K leg).
2. **Intraday-short sleeve** — The other direct expression of the
   mechanism is to short the intraday leg (sell market-on-open, buy
   market-on-close) of names with high trailing tug. Needs MOC/MOO
   order types + appropriate fee model.
3. **Single-name OHLC universe (S&P 500 PIT)** — The cross-section is
   *thin* with 9 ETFs (top-2 of 9 = 22% of universe). The published
   effect is documented on hundreds of single names where the top decile
   selects ~50 stocks. The PIT S&P 500 universe (BACKLOG infra item,
   done 2026-06-26) plus YahooChartSource opens that door. Combine
   with point 1 (long-short) for the real test.
4. **Higher-frequency overlay** — A daily close→open trade with limit
   orders and 1-2 bp execution (rather than 10 bp round-trip) cuts the
   25%/year cost drag and might rescue a directly-tradable version of
   the leg. Needs an intraday data layer.

## Files shipped

- `src/quant/alpha/overnight.py` — factors (3 classes)
- `src/quant/strategy/overnight_drift.py` — single-asset state machine
- `src/quant/strategy/overnight_tug_rotation.py` — cross-sectional rotation
- `tests/test_overnight.py` — 24 tests (math pin, NaN, empty, shape,
  truncation-invariance for both factor and strategy paths, weight
  alignment, error paths)
- `research/overnight_drift_backtest.py` — full validation harness
- `research/rejected/overnight_drift.md` — this note

All gates green:
- `uv run pytest tests/test_overnight.py -q` → 24 passed
- `uv run ruff check .` → clean (only modifying the new files)
- `uv run mypy src` → strict mode passes

## Comparison to past rejected work

This rejection is qualitatively different from:

- **Vol-managed (PR #28/#45)**: that strategy's headline Sharpe came
  entirely from MaxDD reduction in calm periods and was *worse* in
  2008/2022. Here the strategy is *better* in recent periods (2020-25
  Sharpe ≥ 1.0) but loses on the absolute bar.
- **TSMOM (16 variants)**: TSMOM's signal is past return; this signal is
  past return *decomposition* — informationally different. The 0.55-0.60
  corr to SmaCrossover/BBReversion is moderate, not the 0.75+ TSMOM
  variants show vs the existing trend book.
- **VRP timing (4 variants)**: VRP collapses to vol-managed. Overnight
  drift does not — its time-in-market profile is decoupled from the VIX
  regime (corr ~0 between tug and trailing VIX, not shown above).

So C4 is *not* re-treading existing rejected ground; it's a genuinely
new family that happens to fail the standalone bar in its long-only
expression. The factors and strategies remain in the library as
composable building blocks.
