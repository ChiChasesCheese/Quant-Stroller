# VRP timing on US equity basket — REJECTED under the 2026-06 tightened standard

**Branch**: `agent/research-2026-06-27-vrp-timing`
**Author**: 12h research routine, 2026-06-27
**Status**: REJECTED. Code and tests kept (the Factor + Strategy are sound and
reusable); does not cross the new acceptance bar as a standalone strategy.
**Source ticket**: BACKLOG P0 candidate **C2 · Variance Risk Premium timing**.

## 1 · What was tried

Implementation lives at `src/quant/alpha/vrp.py` (the Factor) and
`src/quant/strategy/vrp_timing.py` (the Strategy). 17 unit tests in
`tests/test_vrp_timing.py` cover dtype/shape/UTC discipline, NaN/empty
edge cases, lookahead truncation invariance, and three known-math
spot-checks. All 176 tests in the repo still pass; mypy clean on the
new files; ruff clean on the new files.

### Signal

```
IV²_t  = (VIX_t / 100)²                                  # decimal annualised variance
RV²_t  = Var_{[t-w, t]}(log r) * 252                     # trailing annualised RV
VRP_t  = IV²_t - RV²_t                                   # variance risk premium
state_t = 1 if VRP_{t-lag} > threshold else 0            # long when premium is positive
```

Defaults are literature, not tuned: `rv_window=21` (≈ VIX's 30-calendar-day
horizon), `threshold=0.0` (Bollerslev-Tauchen-Zhou's exact cutoff), `lag=1`
(conservative one-bar execution offset). The literature: Bollerslev-Tauchen-Zhou
(RFS 2009), Carr-Wu (RFS 2009).

### Data

- VIX 1990-01 → 2026-06 from `datasets/finance-vix/master/data/vix-daily.csv`.
- SPY 1995-01 (7922 bars), QQQ 1999-03 (6866 bars), IWM 2000-05 (6558 bars),
  DIA 1998-01 (7152 bars), EFA 2001-08 (6243 bars) via the new
  `YahooChartSource`. **No black-listed series used. No EUR/CHF, no single
  star ticker, no cherry-picked window.**

Headline basket: equal-weight SPY / QQQ / IWM, daily-rebalanced. Costs: 5 bps
per side US equity (literature default for cap-weight ETFs); 10 bps for the
2× cost stress.

## 2 · Headline results — full disclosure

### Full-sample basket (1995/1999/2000 listing → 2026-06)

| series       | Sharpe | CAGR    | MaxDD    | annual vol |
|--------------|-------:|--------:|---------:|-----------:|
| VRP-timed    |  0.504 |  5.88 % | −31.6 %  | 13.0 %     |
| Buy & hold   |  0.557 |  9.68 % | −58.9 %  | 20.3 %     |

VRP timing trades **3.8 pp of CAGR for 27 pp of MaxDD reduction** and ends with
a *slightly lower* Sharpe. The Sharpe-similarity hides that the timed
portfolio's compounded return is materially worse.

### 5-fold expanding OOS (basket)

| fold | test window           | days | VRP Sharpe | BH Sharpe | VRP CAGR | MaxDD   |
|------|----------------------|-----:|-----------:|----------:|---------:|--------:|
| 1    | 2007-08 → 2011-05    |  950 |  **0.861** |     0.263 |  16.0 %  | −21.8 % |
| 2    | 2011-05 → 2015-02    |  950 |      0.507 |     0.908 |   6.1 %  | −19.4 % |
| 3    | 2015-02 → 2018-11    |  950 |      0.364 |     0.682 |   3.4 %  | −11.1 % |
| 4    | 2018-11 → 2022-09    |  950 |  **0.180** |     0.622 |   1.6 %  | −31.6 % |
| 5    | 2022-09 → 2026-06    |  954 |      0.856 |     1.119 |  10.8 %  | −18.0 % |

- **Mean OOS Sharpe = 0.553. Worst-fold = 0.180.**
- VRP beats BH only in fold 1 (2008 GFC + recovery). In the other four folds,
  buy-and-hold dominates by a comfortable margin.
- The 2008 result is the genuinely interesting one and consistent with the
  literature: in the *immediate run-up to and through* a crash, IV expanding
  faster than RV gives a positive VRP signal at the right time.

### 70/30 OOS split (basket)

| split | range                 | VRP Sharpe | BH Sharpe |
|-------|----------------------|-----------:|----------:|
| train | 1995-01 → 2017-01    |   0.522    |  0.443    |
| test  | 2017-01 → 2026-06    |   0.472    |  0.821    |

Same conclusion: in the post-2017 era buy-and-hold's risk-adjusted return
dominates a VRP-timed long-only portfolio by ~35 bps of Sharpe.

### 2× cost sensitivity (cost = 10 bps per side)

- Full-sample basket Sharpe drops to **0.442**.
- Per-fold OOS Sharpe: `[0.81, 0.43, 0.27, 0.12, 0.78]`; **worst fold 0.120**.
- The edge survives doubled cost in mean terms but barely in the bad fold.

### Parameter stability (`rv_window`)

| rv_window | full-sample Sharpe | 5-fold worst | 5-fold mean |
|-----------|-------------------:|-------------:|------------:|
| 15        |              0.526 |        0.379 |       0.622 |
| **21**    |          **0.504** |    **0.180** |   **0.553** |
| 30        |              0.468 |        0.301 |       0.531 |
| 42        |              0.497 |        0.205 |       0.531 |

Sharpe stays in `[0.47, 0.53]` across the neighbourhood, so the headline isn't
a cherry-picked window choice. The 5-fold worst is more sensitive (literature
default 21 is the *worst* of the four) — that fold is dominated by
**2018-11 → 2022-09** which includes COVID + the 2022 rate-hike bear, both
regimes where VRP timing struggled (see below).

### Regime decomposition

| regime           | days | VRP Sharpe | BH Sharpe | VRP CAGR | BH CAGR |
|------------------|-----:|-----------:|----------:|---------:|--------:|
| 2008 GFC         |  377 |  **+0.40** | **−0.44** |   6.9 %  | −22.0 % |
| 2020 COVID       |  484 |     +0.23  |    +1.03  |   2.7 %  | +27.7 % |
| 2022 rate hike   |  251 |  **−0.39** | **−0.86** |  −7.0 %  | −23.9 % |
| 2023-25 calm     |  752 |     +0.88  |    +1.28  |  10.7 %  | +23.3 % |

- 2008 GFC is the **real success**: VRP +0.40 vs BH −0.44 with 28 pp of CAGR
  better. The mechanism worked exactly as advertised in the crash regime.
- 2020 COVID: VRP exited too late, then sat in cash through the V-shaped
  recovery → 24 pp of forgone CAGR.
- 2022 rate hike: VRP loses **less** than BH (−7 % vs −24 %), but **still
  loses money**. The brief explicitly requires "if defensive is the headline,
  2022 must be positive contribution, not merely 'reported as negative'".

### Correlation matrix (SPY daily returns, 2000-01 → 2026-06)

```
                      vrp_timing   sma20_50   sma50_200   bb_rev   buy_and_hold
vrp_timing                 1.000      0.660       0.687    0.414        0.855
sma_crossover_20_50        0.660      1.000       0.568    0.248        0.603
sma_crossover_50_200       0.687      0.568       1.000    0.602        0.663
bb_reversion               0.414      0.248       0.602    1.000        0.428
buy_and_hold               0.855      0.603       0.663    0.428        1.000
```

VRP-timing's correlation with buy-and-hold is **0.855** — i.e. it is, at the
return level, mostly a slightly-de-risked version of "be long equity". This
is the same structural failure as the rejected vol-managed strategies
(BACKLOG REJECTED list, family entry "Volatility-managed / vol-regime timing"
PRs #28/#45). Correlation with the existing trend overlays sits at 0.66-0.69,
above the 0.4 diversification gate.

### Robustness on extra US (DIA) and non-US control (EFA)

| ticker | VRP Sharpe | BH Sharpe | VRP CAGR | BH CAGR |
|--------|-----------:|----------:|---------:|--------:|
| DIA    |     0.569  |    0.564  |   8.2 %  |  9.1 %  |
| EFA    |     0.308  |    0.405  |   3.7 %  |  6.5 %  |

DIA replicates SPY's pattern (Sharpe parity, CAGR loss). EFA — the non-US
control — sees Sharpe degradation as expected (VIX is SPX-specific, so the
signal should not transfer to a non-US equity index). This is **consistent
with the mechanism being real**, just too weak (and too long-correlated) to
ship as standalone.

### Exposure fraction (fraction of bars long, headline params)

```
SPY: 0.869   QQQ: 0.475   IWM: 0.438
```

Asymmetric because RV is asset-specific while VIX is SPX-specific: VIX
under-states QQQ/IWM realized vol, so VRP is negative more often for QQQ/IWM
than for SPY. This is **expected** but means the headline basket is not really
"the same signal applied 3 times" — it is the SPX signal plus two
weaker-signal sleeves.

## 3 · Verdict

Under the **tightened acceptance criteria** spelled out in the task brief:

### Criterion (I)(1) — independent alpha
- Required: basket 5-fold OOS Sharpe ≥ 1.0, worst fold ≥ 0, MaxDD ≤ 30 %.
- Observed: mean 0.553, worst 0.180, MaxDD −31.6 % (≈ at the limit).
- **FAIL**: Sharpe misses by ~0.45.

### Criterion (I)(2) — true diversifier
- Required: basket OOS Sharpe ≥ 0.5 (net of cost) **and** correlation < 0.4 vs
  existing book.
- Observed: 0.504 vs cost (passes), but correlation 0.855 vs buy-and-hold,
  0.66 vs SMA-crossover, 0.41 vs BB-reversion. Far above 0.4 with the broad
  market and the existing trend strategies.
- **FAIL**: it is a market-timing overlay, not a diversifier.

### Criterion (II) gates
- Basket headline (not single-ticker): ✓
- 2× cost survival: ✓ (worst fold 0.12 — barely)
- 2022 positive if defensive is the headline: **FAIL** (−0.39 Sharpe in 2022).
- No black-listed series: ✓
- Worst-fold not catastrophic: ✓

**Bottom line**: The mechanism is real — 2008 GFC defensive value-add is
robust, the negative-control on EFA degrades as predicted, parameter
stability is fine — but as a **standalone, long-only strategy on US
equity** the edge is too small and too correlated with the existing book to
clear the new bar. It is the same failure mode that retired
`vol-managed` (#28 / #45).

## 4 · Why this was worth doing anyway

1. **The code is a reusable primitive.** `quant.alpha.vrp` ships
   `implied_var_from_vix`, `realized_var`, `variance_risk_premium`, and a
   `VRPFactor`. `quant.strategy.vrp_timing.VRPTiming` is fully tested
   (17 tests) and engine-compatible. Future research that wants to use VRP
   as a regime filter, a sub-signal in a panel regression, or a sleeve in a
   long-short portfolio can import these directly.
2. **The 2008 GFC defensive number is independently corroborating evidence**
   for the BTZ (2009) result on US equity. Useful as a prior for any
   future "panic-regime defensive overlay" work.
3. **The negative control (EFA) behaves as expected.** This rules out one
   common false-positive: a spurious signal that "works" on everything would
   suggest data leakage. The fact that EFA's VRP timing is weaker than its
   buy-and-hold reinforces that the SPX-specific signal is doing what it
   says on the tin.

## 5 · What would rescue this

Two paths the maintenance round could take before re-trying:

1. **Long-short variant** — short SPY when VRP_t < 0, long when VRP_t > 0.
   This is what BTZ (2009) actually tested in the original paper, and the
   cleanest way to extract the signal without the equity-beta drag. It needs
   the **long-short engine** that's already listed as an open infrastructure
   item in `research/BACKLOG.md`. If that engine lands, the right next move
   is to rerun VRP timing as long-short. The mechanism's strongest claim is
   **sign-prediction**, not absolute return, so a long-short backtest is the
   honest test.

2. **VRP as a *sleeve* in a multi-strategy overlay** — combined with an
   un-correlated counter-cyclical sleeve (e.g. trend-following + bb-reversion
   + VRP-conditioned long-only). The current correlations show VRP is closer
   to "be long equity" than to either trend or reversion sleeves; combining
   may produce a smoother surface even if standalone Sharpe is below the
   ship gate. This is a **portfolio**-level question and out of scope for
   a single-strategy ship.

Neither of these justifies merging the current code as the headline.

## 6 · What we are explicitly **not** doing

- Tuning `threshold` post-hoc to make the OOS numbers look better. The
  literature value (`0`) underperforms in this dataset; declaring some
  z-scored threshold "better" without out-of-sample evidence would be the
  exact in-sample mining the brief forbids.
- Cherry-picking the regime decomp to lead with 2008 GFC. The honest read is
  fold-3 + fold-4 dominate the post-2014 reality and they are *worse*
  than buy-and-hold.
- Calling it a "crisis alpha" with an asterisk. The 2022 result fails the
  brief's explicit "defensive must be positive in 2022" gate.

## 7 · Recommended BACKLOG action

Move `C2 · Variance Risk Premium timing` to **REJECTED** with this note as
the reference, until either (a) the long-short engine lands and the
long-short variant is tested, or (b) a portfolio-level multi-sleeve test
demonstrates it earns its slot as a sleeve.

Do **not** re-explore single-asset long-only VRP timing in the absence of
new mechanism. The defining anti-pattern is now documented.
