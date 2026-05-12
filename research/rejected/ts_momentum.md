# TSMomentum (FX) — REJECTED

**Author**: `agent/research-2026-05-12-ts-momentum`
**Status**: rejected — does not meet the project's acceptance criteria on
the **traditional-market** universe (USD-quote FX majors, 2010–2026).
Crypto cross-check is positive but per the task spec, crypto cannot be the
anchor of an acceptance decision.

## 1 · Selection rationale

Per `CLAUDE.md` and the run brief, the repo as of `main` carries 12
strategies including a Donchian-breakout `trend_following`, a
cross-sectional `cs_momentum`, two rank-based `dual_momentum*`, a
risk-parity-weighted `topk_momentum_rp`, plus the recently-accepted
`bb_reversion`. None of them implement the canonical **per-asset,
sign-of-own-past-return long/short, vol-targeted** time-series
momentum of Moskowitz–Ooi–Pedersen 2012 ("Time Series Momentum",
J. Financial Economics 104). MOP-style TSMOM is the single most-cited
multi-asset alpha in academic finance and is mechanically distinct
from the rank-based / breakout / cross-sectional momentum machinery
already in the repo:

- Sign-based per asset (no cross-sectional ranking).
- Symmetric long/short (existing strategies are long-only).
- Trade-on-flip (vs Donchian's trade-on-breakout).

It also fits the round's constraint that the primary validation
universe be **traditional** (US equity allowlist is blocked by the
sandbox — see meta note below — but FX is reachable). The MOP paper
documents TSMOM on **58 instruments spanning equity indices, FX,
commodities, and bond futures** with significance in each class
*individually*. The natural cut for this round is the FX sub-universe.

## 2 · Strategy formulation (for reproducibility)

For a single price series `close[t]` and a lookback `L`:

```
ret[t]    = close[t] / close[t - L]  -  1
raw[t]    = sign(ret[t])               ∈ {-1, 0, +1}
state[t]  = raw[t - 1]                 # one-bar causal shift
```

Position size at the portfolio level is `state * (vol_target /
realized_vol)` clipped to a leverage cap (default 2.0), where
`realized_vol` is the trailing 60-day annualized stdev of log returns.

Default parameters (literature, **not** tuned):

| Param | Value | Source |
|---|---|---|
| `lookback`            | 252 (12 months) | MOP 2012 |
| `smooth_window`       | 0 (off)         | MOP 2012 |
| `zero_band`           | 0 (off)         | MOP 2012 |
| `vol_target` (per-asset, ann.) | 10 % | AQR practitioner standard |
| `vol_window`          | 60 trading days | AQR practitioner standard |
| `leverage_cap`        | 2.0×            | conservative |

Code: `research/rejected/ts_momentum_strategy.py`
Harness: `research/rejected/ts_momentum_backtest.py`

## 3 · Data and backtest setup

| Universe | Source                                             | Range          | Fees (bps) |
|----------|----------------------------------------------------|----------------|-----------:|
| USD/EUR  | `datasets/exchange-rates` (Fed H.10 daily)         | 1999-01-04..   |         2  |
| USD/GBP  | `datasets/exchange-rates`                          | 1971-01-04..   |         2  |
| USD/AUD  | `datasets/exchange-rates`                          | 1971-01-04..   |         2  |
| USD/NZD  | `datasets/exchange-rates`                          | 1971-01-04..   |         2  |
| USD/JPY  | `datasets/exchange-rates`                          | 1971-01-04..   |         2  |
| USD/CHF  | `datasets/exchange-rates`                          | 1971-01-04..   |         2  |
| USD/CAD  | `datasets/exchange-rates`                          | 1971-01-04..   |         2  |
| BTC      | `coinmetrics/data/btc.csv` (PriceUSD)              | 2010-07..      |        10  |
| ETH      | `coinmetrics/data/eth.csv`                         | 2015-08..      |        10  |

Backtest window 2010-01-01 → 2026-05-01 (≈ 16 years on FX, 11 / 11 on
crypto). Costs per task spec; annualization 252 days.

The `datasets/exchange-rates` file is the Federal Reserve H.10 daily
reference-rate series, normalized to a uniform *foreign-per-USD* quoting
convention. A rising price means the USD is appreciating against that
foreign currency. TSMOM is sign-symmetric so the convention only affects
the interpretation of long/short — never the math.

Equity universe (SPY / QQQ / AAPL) remains unreachable from the sandbox
allowlist. The previous round's `research/meta/2026-05-07-bottlenecks.md`
remains the open infrastructure item; this round confirms FX is a
workable traditional-market substitute *for data*, even if FX TSMOM does
not pass the acceptance bar on its own.

## 4 · Headline numbers (full-sample + 70/30 OOS)

`TSMomentum(lookback=252)`, vol-target 10 % per asset, 2 bps FX, 10 bps crypto.

### FX (primary, in-scope for acceptance)

| Pair    | Full Sharpe | Full CAGR | Full MaxDD | IS Sharpe | **OOS Sharpe** | OOS MaxDD |
|---------|------------:|----------:|-----------:|----------:|---------------:|----------:|
| USD/EUR |       +0.05 |    +0.0 % |    −28.4 % |     +0.16 |      **−0.20** |   −28.4 % |
| USD/GBP |       −0.19 |    −2.4 % |    −36.3 % |     −0.14 |      **−0.28** |   −28.5 % |
| USD/AUD |       +0.18 |    +1.3 % |    −24.9 % |     +0.29 |      **−0.07** |   −23.2 % |
| USD/NZD |       −0.19 |    −2.4 % |    −41.0 % |     −0.17 |      **−0.22** |   −22.1 % |
| USD/JPY |       +0.34 |    +3.0 % |    −35.5 % |     +0.21 |      **+0.61** |   −18.8 % |
| USD/CHF |       −0.37 |    −4.4 % |    −67.8 % |     −0.39 |      **−0.30** |   −29.2 % |
| USD/CAD |       −0.14 |    −1.8 % |    −50.7 % |     +0.07 |      **−0.61** |   −32.6 % |

### Equal-weight FX-7 basket (primary headline)

| Window | Sharpe | CAGR | MaxDD |
|---|---:|---:|---:|
| Full sample 2010-01..2026-05 | **−0.08** | −0.64 % | −22.2 % |
| OOS (last 30 %) | **−0.25** | −1.70 % | −19.1 % |

### Crypto cross-check (informational only — cannot anchor acceptance)

| Asset | Full Sharpe | Full MaxDD | OOS Sharpe | OOS MaxDD |
|-------|-----:|-----:|-----:|-----:|
| BTC   | +1.04 | −36 % | +0.54 | −32 % |
| ETH   | +0.47 | −58 % | −0.30 | −56 % |

The FX result is **negative net of fees**, both in-sample and out-of-
sample, on every pair except USD/JPY. The basket is negative.

## 5 · Robustness

### 5.1 · 5-fold expanding walk-forward (fixed-parameter)

Per-pair OOS Sharpe across 5 contiguous folds 2012-2026:

| Pair    | F1   | F2   | F3   | F4   | F5   | Mean  | Median |
|---------|-----:|-----:|-----:|-----:|-----:|------:|-------:|
| USD/EUR |+0.29 |+0.44 |+0.05 |+0.20 |−0.47 | +0.10 |  +0.20 |
| USD/GBP |−0.88 |+0.48 |−0.16 |+0.02 |−0.21 | −0.15 |  −0.16 |
| USD/AUD |+0.13 |+0.69 |+0.27 |+0.09 |+0.03 | +0.24 |  +0.13 |
| USD/NZD |−1.08 |+0.33 |−0.14 |+0.43 |−0.57 | −0.21 |  −0.14 |
| USD/JPY |+1.22 |+0.09 |−0.43 |+0.78 |−0.19 | +0.29 |  +0.09 |
| USD/CHF |+0.08 |−1.00 |−0.71 |−0.35 |−0.21 | −0.44 |  −0.35 |
| USD/CAD |+0.27 |+0.54 |−0.65 |−0.17 |−0.49 | −0.10 |  −0.17 |

USD/JPY is the only pair where TSMOM is consistently positive (3 of 5
folds positive, fold-1 Sharpe +1.22). All other pairs are mixed or
negative across folds. The fold-by-fold instability is **not a
parameter-sensitivity artefact** — the strategy uses MOP's fixed
12-month prior; it is regime instability of the underlying FX series.

### 5.2 · Parameter grid (full-sample Sharpe; lookback × smooth_window)

Reading: the literature default is `lookback=252, smooth=0`. We sweep
`{63, 126, 189, 252, 315}` × `{0, 5, 10}` to check that the default
isn't an artifact of the grid centre. Numbers are full-sample
Sharpes — they are *not* used for parameter selection.

USD/JPY (the only standout single asset):

```
          smooth_0  smooth_5  smooth_10
lookback
63          0.249     0.406      0.436
126         0.145     0.273      0.193
189         0.063     0.143      0.169
252         0.341     0.419      0.538   ← default
315        -0.028     0.073      0.083
```

USD/CHF (the worst single asset):

```
          smooth_0  smooth_5  smooth_10
lookback
63         -0.495    -0.460     -0.300
126        -0.469    -0.590     -0.468
189        -0.177    -0.113      0.019
252        -0.365    -0.288     -0.207
315        -0.627    -0.449     -0.431
```

Two observations:

1. **The grid is broadly flat or negative.** On 5 of 7 FX pairs no
   `(lookback, smooth)` cell crosses Sharpe 0.5. The strategy isn't
   "almost there with a different param" — it has structurally low
   signal in this universe & window.
2. **USD/JPY's grid is uniformly positive.** Every cell is ≥ 0, and
   the default `252 / 10` cell is the best in its row. This is the
   one place TSMOM is doing what the literature says it should:
   in a sustained directional regime (BoJ pinned-rate vs Fed hiking
   cycle 2022-2024), the sign of the trailing return is a real
   predictor.

### 5.3 · Regime breakdown — FX-7 equal-weight basket

| Regime                 | Sharpe | CAGR    | MaxDD   |
|------------------------|-------:|--------:|--------:|
| 2020 COVID/recovery    |  +1.13 |  +7.1 % |  −6.1 % |
| 2021 reflation/bull    |  −1.05 |  −7.0 % |  −7.9 % |
| 2022 rate hikes/bear   |  +1.06 |  +9.0 % |  −6.8 % |
| 2023 disinflation      |  −1.07 |  −4.9 % |  −6.2 % |
| 2024 sticky USD        |  −0.95 |  −5.1 % |  −9.3 % |
| 2025 cycle late        |  −0.12 |  −0.9 % |  −5.2 % |

The story is economically coherent:

- **2020 COVID** — sharp directional moves (USD safe-haven bid +
  later DXY decline). TSMOM caught the regime change.
- **2022 rate-hike cycle** — DXY rallied ~16 % into Sept-2022,
  classic TSM regime. Basket Sharpe +1.06.
- **2021, 2023, 2024** — choppy, range-bound USD. TSMOM whipsaws.
  These are the regimes the academic literature is most explicit
  about ("trend pause"; AQR has documented the post-2009 "lost
  decade for trend").

This regime story is the only criterion the strategy comes close to
passing: it does deliver in high-volatility / clear-trend regimes
(2020, 2022). But the **regime mix of 2010-2026 has been net-bad
for FX trend**, and we cannot in honesty claim a strategy "works"
if it loses money over the OOS window because of an unfavourable
regime mix it has no mechanism to detect.

### 5.4 · Correlation matrix (daily TSMOM returns vs existing strategies, on FX)

`TSMomentum(252)` daily returns vs `BBReversion` and `SmaCrossover`
(no vol scaling on either side; pure signal-state correlation):

| Pair    | TSMOM-vs-BBReversion | TSMOM-vs-SmaCrossover | TSMOM-vs-BuyHold |
|---------|---------------------:|----------------------:|-----------------:|
| USD/JPY |                0.301 |                 0.409 |            0.246 |
| USD/CHF |                0.080 |                 0.295 |           −0.010 |
| USD/EUR |                0.274 |                 0.291 |            0.208 |

Pair-averaged: 0.218 (vs BBReversion), 0.332 (vs SmaCrossover). Both
are below the 0.4 hurdle in *aggregate*, but the **USD/JPY-vs-
SmaCrossover** cell at 0.409 sits a hair above the bar — and the
correlation is mechanically expected: USD/JPY's 2022-2024 directional
run produces a state path that SmaCrossover's fast/slow signal
tracks closely. This is not a clean criterion-2 pass like
`bb_reversion`, which delivered pair-level correlations of
0.04 / 0.16 / 0.01.

## 6 · Acceptance criteria scoring

| Criterion                                       | Result | Note |
|--------------------------------------------------|--------|------|
| 1 · OOS Sharpe ≥ 1.0, MaxDD ≤ 30 %, params stable | **FAIL** | Basket OOS Sharpe −0.25; only USD/JPY has positive OOS Sharpe (+0.61), still well below 1.0. |
| 2 · Corr < 0.4 vs existing strategies (FX)        | **MIXED** | Pair-averaged ≤ 0.34, but USD/JPY-vs-SmaCrossover = 0.41 breaches the bar. |
| 3 · Strong regime sub-period + economic story     | **PARTIAL** | Sharpe +1.06 (2022 rate-hike) and +1.13 (2020 COVID), clean macro story. But Sharpe < 0 in 3 of 6 regimes (2021, 2023, 2024). |

The OR-rule is "at least one criterion passes on traditional
markets". None passes cleanly. **Rejected.**

## 7 · Why this was foreseeable (and why it's still worth documenting)

The result is consistent with industry knowledge:

- **AQR**, "You Can't Always Trend When You Want" (2020) and
  related notes: documents the 2009-2019 trend-following drought.
- **BarclayHedge CTA Index**: roughly flat 2010-2019 vs +6 %/yr
  expected. The CTA industry's worst decade is precisely our
  in-sample window.
- **Hurst-Ooi-Pedersen 2017** extension of MOP back to 1880: TSMOM
  works on average but with **multi-year drawdowns of 30 %+** that
  show up in 2010-2019 specifically.

The strategy is *not broken*. It's a well-defined, literature-fixed
signal applied to a 16-year window that happens to be a known
trend-unfriendly regime. The crypto cross-check shows the same
mechanic produces positive Sharpe in higher-vol assets, which is
again exactly what the literature predicts.

## 8 · What would change the verdict

1. **Equity-index TSMOM (SPY / QQQ / TLT)** — MOP's *strongest*
   single-class result was on equity indices, not FX. Once the
   sandbox allowlist gains an equity-OHLC source (see
   `research/meta/2026-05-07-bottlenecks.md`), re-run this same
   harness on SPY/QQQ/TLT/IEF. Priors: equity-index TSMOM has
   continued to work post-2010 in the academic literature.
2. **Commodity futures** — the other strong MOP sub-class. Not
   available in the current allowlist.
3. **Multi-class basket** — MOP's headline Sharpe (~1.5) came from
   58 instruments across 4 classes, not from FX alone. The
   diversification benefit of crossing FX / equity / rates /
   commodities was material. A 4-class basket is the natural next
   step but again requires the missing data sources.
4. **Carry overlay** — Asness-Moskowitz-Pedersen 2013 showed
   carry-and-momentum portfolios outperform either signal alone
   in FX. Adding interest-rate-differential carry (e.g. via
   short-rate diffs) is the next *honest* iteration on the FX-only
   universe; it cannot be done from raw price alone.
5. **A "trend-on-shock-only" version** — restrict TSMOM to bars
   where realized vol is above an expanding-quantile threshold.
   The `vol_floor_pct` knob exists in the strategy; a brief sweep
   (see harness §A with `vol_floor_pct ∈ {0, 0.3, 0.5}`) does not
   move the needle enough to flip the verdict, but the regime
   breakdown suggests a more principled gate (e.g. a structural-
   break detector) might.

## 9 · Files added / modified by this round

```
research/data_loader.py                                (+72)   add FX-from-Fed-H.10 loader
research/rejected/ts_momentum_strategy.py              (+220)  strategy reference impl
research/rejected/ts_momentum_backtest.py              (+330)  validation harness
research/rejected/ts_momentum.md                       (this file)
src/quant/strategy/ts_momentum.py                      (not shipped — rejected)
tests/test_ts_momentum.py                              (not shipped — rejected)
```

The FX loader stays in `research/data_loader.py` because it is
infrastructure that future research notes can re-use — exactly the
follow-up item raised in the previous round's bottlenecks file.

No code in `src/quant/` is touched by the rejection. The
`src/quant/alpha/price_vol.py` and `tests/` directories are unchanged
relative to `main`.

## 10 · Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run python research/rejected/ts_momentum_backtest.py
```

The first run pulls a single ~5 MB CSV from
`raw.githubusercontent.com/datasets/exchange-rates` and caches it under
`research/data/fed_h10_daily.parquet`. Subsequent runs are fully offline.

The 16 unit tests for the strategy (covering ctor validation, sign
correctness on monotone series, zero-state on constant series, V-shape
flip ordering, leading-NaN handling, no-lookahead causality, vol-floor
filter, and VBT smoke test) were green at the time of rejection but
have been removed from `tests/` along with the strategy code, in
keeping with the project convention of shipping only accepted code
into `src/`. They can be reconstructed from the docstrings and
properties in `research/rejected/ts_momentum_strategy.py`.
