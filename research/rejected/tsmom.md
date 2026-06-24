# TSMomentum (AQR-style time-series momentum) — REJECTED on G10 FX

**Author**: agent/research-2026-06-24-tsmom
**Status**: rejected against the CLAUDE.md acceptance criteria. Strategy
implementation (`src/quant/strategy/tsmom.py`, 15 unit tests, mypy-strict)
is kept in the repo as a tested primitive for future use; it should not
be enabled in any production allocation as a standalone strategy on FX
based on this validation.

## 1 · Direction and motivation

CLAUDE.md required the new strategy to be validated on **traditional**
markets (equities or FX), with crypto allowed only as supplementary
robustness evidence. The sandbox network policy continues to block
`yfinance`, `ccxt`, `query1.finance.yahoo.com`, `api.stlouisfed.org`,
`stooq.com`, all Alpaca endpoints, and every crypto venue — only
`raw.githubusercontent.com` is reachable. (Status confirmed via
``curl $HTTPS_PROXY/__agentproxy/status``.)

For traditional-market data this round therefore had exactly one usable
high-quality source: the Federal Reserve's daily H.10 / G.5 nominal FX
rates, mirrored as ``datasets/exchange-rates`` on GitHub. 22 country
lines, 1971-present, all business days. The previous round's note
(``research/meta/2026-05-07-bottlenecks.md``) had identified only VIX
inside the allowlist; this is a strict improvement and unlocks a true
multi-asset FX panel.

Given that data substrate, the natural alpha candidate from the brief's
hedge-fund-shape list was **AQR-style time-series momentum**
(Moskowitz-Ooi-Pedersen 2012, "Time Series Momentum", JFE). This is
distinct from every existing strategy in the repo:

  - cross-sectional momentum (cs_momentum / dual_momentum* /
    topk_momentum_rp) ranks **across** assets;
  - trend_following uses Donchian **breakouts**, not past-return sign;
  - risk_parity / universal_rp / momentum_tilted_rp do inverse-vol;
  - bb_reversion is mean-reversion;
  - sma_crossover, grid are single-asset event-driven.

None of them is "per-asset binary sign of past 12-month return,
inverse-vol risk-budgeted, long-only with cash residual" — which is
exactly the AQR TSMOM construction.

## 2 · Implementation

See `src/quant/strategy/tsmom.py`. Class: `TSMomentum`, inherits
`PortfolioStrategy`. Strictly causal (`pct_change(L)` and
`rolling(W).std()` are backward-looking; the engine applies one
additional `shift(1)` at execution).

Defaults are literature-fixed (not tuned):

| param | default | source |
| ----- | ------- | ------ |
| lookback           | 252    | 12 months — AQR original |
| vol_window         | 60     | industry standard for realized-vol sizing |
| target_vol         | 0.10   | 10% per-asset annualized |
| max_weight_per_asset | 0.30 | three-name concentration cap |
| rebalance_period   | 21     | monthly on a 252-day calendar |

Tests: `tests/test_tsmom.py` covers ctor validation, shape/dtype/index
alignment, empty input, NaN-heavy / late-listed columns, sign semantics,
inverse-vol ordering, per-asset cap, long-only no-leverage row-sum cap,
rebalance gating, and the lookahead **truncation-invariance reflex**
(strategy weights at every t ≤ T must be identical whether the panel is
truncated at T or runs to T+300). 15 tests pass; full repo suite goes
from 64 to 79 tests, all green; `uv run mypy src/quant/strategy/tsmom.py`
clean; `ruff check` clean.

## 3 · Backtest setup

- Universe: 11 currencies from the Fed FX panel — EUR, JPY, GBP, CAD,
  CHF, AUD, NZD, SEK, NOK, DKK, SGD. All normalized to "USD per 1 unit
  of foreign currency" so that "price up" == "this currency appreciates
  vs USD" (the Fed quotes 4 of these as USD-per-FX-unit and the other 7
  as FX-unit-per-USD; the data loader inverts the latter).
- Window: 2018-01-01 → 2026-06-10 = 2,203 business days = ~8.4 years.
- Costs: 2 bps per trade (CLAUDE.md FX line).
- Walk-forward: 5 expanding-window OOS folds. No parameter tuning, so
  the "train" portion is purely the warm-up needed to fill the 252-day
  lookback at the first test bar.
- Stability grid: lookback ∈ {126, 252, 378} on the basket.
- Regime cuts: 2020-2021 (COVID), 2022 (Fed hiking cycle), 2023-2025.
- Correlation: daily-return correlation with 6 existing portfolio
  strategies run on the **same** FX panel.

## 4 · Results

### 4.1 · Per-currency single-asset TSMOM (full window)

```
ccy  total_return    cagr  sharpe  sortino  max_drawdown  calmar
EUR       -0.0091 -0.0010 -0.0626  -0.0575       -0.0551 -0.0189
JPY       -0.0309 -0.0036 -0.2696  -0.1999       -0.0474 -0.0756
GBP        0.0031  0.0004  0.0287   0.0250       -0.0684  0.0053
CAD       -0.0324 -0.0038 -0.4057  -0.3380       -0.0398 -0.0944
CHF        0.0403  0.0045  0.2921   0.3339       -0.0337  0.1345
AUD        0.0072  0.0008  0.0458   0.0543       -0.0787  0.0104
NZD        0.0651  0.0072  0.3054   0.3700       -0.0535  0.1353
SEK        0.0225  0.0025  0.1551   0.1460       -0.0423  0.0601
NOK       -0.0130 -0.0015 -0.0776  -0.0600       -0.0640 -0.0234
DKK        0.0106  0.0012  0.1025   0.1058       -0.0400  0.0302
SGD        0.0008  0.0001  0.0152   0.0162       -0.0176  0.0055
```

Best single-asset Sharpe: NZD 0.31, CHF 0.29. Worst: CAD -0.41. The
spread is wide and the median is barely positive — no individual
currency clears the 1.0 Sharpe bar.

### 4.2 · FX basket (full window, in/OOS combined)

```
total_return    0.0587
cagr            0.0065
sharpe          0.1443
max_drawdown   -0.1698
calmar          0.0385
```

A 0.14 Sharpe over 8 years, with a -17% drawdown. Far below criterion
1's threshold of Sharpe ≥ 1.0.

### 4.3 · 5-fold walk-forward OOS

```
 fold test_start   test_end    cagr  sharpe  max_drawdown
    1 2021-05-18 2022-05-20   0.005   0.111         -0.066
    2 2022-05-23 2023-05-25   0.024   0.293         -0.106
    3 2023-05-26 2024-05-29  -0.025  -0.696         -0.044
    4 2024-05-30 2025-06-03  -0.020  -0.309         -0.072
    5 2025-06-04 2026-06-10   0.009   0.223         -0.038

OOS mean Sharpe   : -0.076
OOS median Sharpe :  0.111
OOS worst Sharpe  : -0.696
```

Negative mean, three folds below zero. The single positive-Sharpe fold
that the strategy can defend is fold 2 — the Fed hiking cycle period.

### 4.4 · Parameter stability

```
 lookback   sharpe  max_drawdown
      126   -0.077        -0.202
      252    0.144        -0.170
      378   -0.098        -0.142
```

The optimum (252) sits between two regions of *negative* Sharpe.
Neighbouring lookbacks change the sign of the Sharpe. This is the
opposite of robust — by the brief's "≤30% degradation at neighbouring
parameters" yardstick, this is an unambiguous fail.

### 4.5 · Regime decomposition

```
              regime    cagr  sharpe  max_drawdown
   2020-2021 (COVID)  -0.003  -0.026        -0.078
 2022 (bear / hikes)   0.077   0.753        -0.104
2023-2025 (recovery)  -0.013  -0.263        -0.097
```

One regime out of three works. The 2022 hiking cycle (Sharpe 0.75,
CAGR 7.7%) is economically clean — synchronized USD strength while the
Fed front-ran the global tightening cycle gave time-series momentum a
clear directional macro tape to ride. But this regime accounts for ~12
months out of 100. The 2020-21 COVID stop-go and the 2023-25 cross-
currents drag the basket flat-to-negative.

### 4.6 · Correlation with existing portfolio strategies on the same FX panel

```
                    cs_mom risk_par univ_rp mom_til_rp topk_mrp dual_mom tsmom_NEW
cs_momentum          1.00   0.20    0.12    0.11       0.09     0.32     0.31
risk_parity          0.20   1.00    0.18    0.10      -0.02     0.07    -0.01
universal_rp         0.12   0.18    1.00    0.98       0.91     0.49     0.65
momentum_tilted_rp   0.11   0.10    0.98    1.00       0.96     0.49     0.65
topk_momentum_rp     0.09  -0.02    0.91    0.96       1.00     0.48     0.64
dual_momentum        0.32   0.07    0.49    0.49       0.48     1.00     0.79
tsmom_NEW            0.31  -0.01    0.65    0.65       0.64     0.79     1.00

tsmom_NEW max |corr| : 0.79  (vs dual_momentum)
tsmom_NEW mean |corr|: 0.51
```

0.79 with dual_momentum, 0.65 with universal_rp / momentum_tilted_rp /
topk_momentum_rp. Above the brief's 0.4 diversification threshold.
TSMOM long-only ends up looking like a more passive cousin of the
regime-filtered RP / momentum stack — it loads on similar "USD weakens →
go long G10" macro factor exposure.

### 4.7 · Supplementary: crypto cross-check (BTC + ETH, daily 2018-2026)

```
total_return    1.687
cagr            0.125
sharpe          0.834
max_drawdown   -0.217
calmar          0.576
```

Implementation works correctly on a clean trending universe: positive
Sharpe, positive CAGR, drawdown bounded by the per-asset cap. **This
result is not a basis for acceptance** — the brief is explicit that
acceptance lives or dies on traditional markets.

## 5 · Why this fails the acceptance criteria

Restating CLAUDE.md criteria (OR; one is enough):

  1. **OOS Sharpe ≥ 1.0 + MaxDD ≤ 30% + parameter stable on ≥1
     traditional symbol.** Best single-asset Sharpe is 0.31 (NZD).
     Basket walk-forward median 0.11. Parameter sweep flips sign at
     adjacent lookbacks. **FAIL.**
  2. **Correlation < 0.4 with existing strategies on traditional
     markets.** Max abs corr 0.79 (dual_momentum), mean 0.51, and
     0.65 with three of the RP-momentum stack. **FAIL.**
  3. **Strong regime performance with clean economic story.** 2022
     hiking cycle delivers Sharpe 0.75 with a clear macro narrative
     (synchronized USD trend during global tightening); but the
     other 7 years out of 8 either net zero (2020-21) or actively
     lose (2023-25). A single-regime alpha is interesting evidence
     for further research, not a free-standing strategy. **PARTIAL,
     not strong enough on its own.**

## 6 · Why long-only TSMOM struggles on the G10 FX cross of USD

Three structural reasons specific to this asset class and this period:

  1. **FX is mean-reverting at short-to-medium horizons.** The
     long-run drift of any major FX pair against the USD is ≈ 0 (real
     interest-rate parity says PPP eventually reasserts). Equities and
     commodities drift up, FX drifts sideways. TSMOM that ignores the
     drift compounds whipsaws into a long-only book.

  2. **Long-only halves the signal.** AQR's original TSMOM is
     long/short — the negative-sign months (short the currency) carry
     half the Sharpe. The repo's `PortfolioStrategy` ABC is long-only,
     so we drop the short side entirely. On FX, where ~half the
     calendar is "wrong-sign" for any given pair, this is materially
     more costly than on equities/commodities.

  3. **2023-2025 has been a USD-volatile, non-trending regime.** The
     DXY chopped between 100 and 107 for most of 2023-24 with no
     directional commitment; long-only G10 trend strategies bled. This
     is the period that dominates folds 3-4 of the walk-forward and
     dragged the mean Sharpe negative.

The brief warned: "do not cherry-pick time windows or parameters". The
honest read of this evidence is: long-only TSMOM on G10 FX vs USD does
not pass standalone acceptance during 2018-2026.

## 7 · What would be needed to revisit

Concrete conditions that would make this worth re-testing:

  1. **Long/short upgrade**, once `PortfolioStrategy` gains shorting
     semantics or once we extend to a long/short ABC. AQR-style
     long/short TSMOM on G10 FX historically nets Sharpe ~0.45-0.55
     after costs (Moskowitz et al. 2012 Table II) — a much fairer test.
  2. **Multi-asset-class universe** that includes a trending asset
     class beyond FX: equity index futures (ES, NQ), bond futures (ZN,
     ZB), commodities (GC, CL). TSMOM's original paper got Sharpe ~1.4
     gross from a *diversified* 58-instrument universe — single asset
     class is a structurally weaker test. Requires futures or
     macro-ETF data inside the sandbox allowlist, neither of which is
     currently available.
  3. **Carry overlay** that ranks currencies by **short-rate
     differential** instead of (or in combination with) past return.
     Requires daily short-rate-by-currency data (Fed H.15 or the BIS
     immediate-rate series) — not yet available inside the sandbox
     allowlist.
  4. **Regime conditioning**: pair TSMOM with a USD-vol or DXY-trend
     filter and only trade FX TSMOM during "strong USD-trend regimes".
     This would chop the equity curve heavily but might rescue the
     Sharpe in the bear-2022-like windows. A separate, dedicated
     research note rather than a parameter sweep on this strategy.

## 8 · What is left behind in the repo

  - `src/quant/strategy/tsmom.py` — the strategy class itself,
    well-documented, mypy-strict, 174 LOC. Future agents can use
    `TSMomentum` as a primitive inside a long/short wrapper, or
    compose it with a regime filter from `regime.py`.
  - `tests/test_tsmom.py` — 15 unit tests, including the lookahead
    truncation-invariance reflex. These are valuable independent of
    whether the strategy is "accepted" — they pin down the contract.
  - `research/data_loader.py` — extended with `fetch_fx_panel()`.
    Future agents working on any FX strategy can import this directly
    without re-implementing the Fed-CSV → wide-panel → quote-convention
    plumbing.
  - `research/tsmom_backtest.py` — reproducible end-to-end harness
    (per-symbol, walk-forward, parameter stability, regime, correlation,
    crypto). ~370 LOC; can be retargeted by editing `FX_UNIVERSE`,
    `START`, `END`, or by importing the helpers.

## 9 · Reproducibility

```bash
uv run pytest tests/test_tsmom.py -q          # 15 / 15 pass
uv run mypy src/quant/strategy/tsmom.py        # clean
uv run ruff check src/quant/strategy/tsmom.py tests/test_tsmom.py  # clean
uv run python research/tsmom_backtest.py       # ~3-10s after caches warm
```

Network requirements: a one-time fetch of `datasets/exchange-rates`
(daily.csv, ~7.6 MB) and optionally `coinmetrics/data` (`btc.csv`,
`eth.csv`) over the agent proxy. Both cache to
`research/data/fx_raw.csv` / `*.parquet` and `<sym>.parquet`. The
Fed CSV is the one with intermittent IncompleteRead failures on this
proxy — the loader retries up to 3× per CLAUDE.md's network discipline.
