# VIXPanicReversion — REJECTED (near-miss)

**Author**: agent/research-2026-06-02-vix-panic
**Status**: rejected — no acceptance criterion cleared on traditional-market validation.
**Recommend retrying when**: see §6 (decorrelating mechanic, refined entry timing,
additional equity vendors for 2021-04+ data).

## 1 · Selection rationale

Per task brief, novel strategy directions still un-implemented in the
repo include VIX-conditioned mean reversion (variance risk premium) and
pairs / cointegration. VRP-style was picked because:

- The Connors "VXstretch" pattern (buy SPY when VIX is far above its
  short-term mean and the index is above its 200-DMA) has a published
  academic basis (Carr-Wu 2009; Bollerslev-Tauchen-Zhou 2009;
  Bekaert-Hoerova 2014).
- It is a cross-asset signal (VIX -> SPY), structurally different from
  the existing repo's strategies, all of which compute signals from the
  traded asset's own price.
- Pairs trading needs short support, which neither the single-asset
  `Strategy` ABC nor `PortfolioStrategy` (long-only sum ≤ 1) currently
  expose; it would have required either bumping the ABC or writing a
  parallel synthetic-spread harness. Out of scope for this round.

## 2 · Strategy formulation

For a single equity time series ``close[t]`` and a VIX time series
``vix[t]`` aligned by date, with rolling windows w_vix (z-score),
w_trend (filter):

```
vix_z[t] = (vix[t] - mean(vix, w_vix)[t-1]) / std(vix, w_vix)[t-1]
trend_ok[t] = close[t] > SMA(close, w_trend)[t-1]

long_entry[t] = (vix_z[t] > z_long) AND trend_ok[t]
long_exit[t]  = (vix_z[t] < z_exit) OR (held_for_max_hold_bars)
```

All rolling stats are ``shift(1)`` so today's close/VIX are not in their
own reference windows.

Default parameters (literature, not tuned):
- ``vix_window = 60``, ``z_long = 1.5``, ``z_exit = 0.0``
- ``trend_window = 200``, ``max_hold = 10``

A Connors-style price-rebound exit (``close > SMA(close, exit_window).shift(1)``)
was tried and exposed as ``exit_window`` parameter (default 0 = disabled).
Empirically it triggered on the natural day-after-entry bounce and cut
multi-day rebounds short, dropping SPY full-sample Sharpe from 0.32 to
0.18. It is kept available for ablation but not the default; see §5.4.

## 3 · Data and backtest setup

| Symbol | Source                                       | Range           | Notes                       |
|--------|----------------------------------------------|-----------------|-----------------------------|
| SPY    | `QuantConnect/Lean` daily zip                | 1998-01 → 2021-03 | Lean format; deci-cent units rescaled |
| QQQ    | `QuantConnect/Lean` daily zip                | 1999-03 → 2021-03 | same                        |
| IWM    | `QuantConnect/Lean` daily zip                | 2000-05 → 2021-03 | small-cap robustness check  |
| AAPL   | `QuantConnect/Lean` daily zip                | 1998-01 → 2021-03 | single-stock robustness     |
| VIX    | `datasets/finance-vix` daily CSV (signal)    | 1990-01 → 2026-05 | merged on date              |

Note that ``research/data_loader.py`` was extended with
``fetch_lean_equity()`` and ``merge_with_vix()`` to support this run —
that infrastructure piece is genuinely useful for future agents and is
preserved on this branch regardless of the strategy outcome. It
partially resolves bottleneck #2 in
``research/meta/2026-05-07-bottlenecks.md`` (no equity OHLC available
in the sandbox); we now have SPY/QQQ/AAPL/IWM/IBM/BAC/AIG/GOOG/EEM/USO
through 2021-03 inside the allowlist. The 2021-04 → today gap remains.

Engine: same lightweight close-to-close harness as
``research/bb_reversion_backtest.py`` (vectorbt-free, fees per side).
Costs: 5 bps/side per US-equity task spec, 252 ppy.

## 4 · Headline numbers (literature defaults, no tuning)

| Symbol | Full Sharpe | OOS Sharpe (70/30) | OOS MaxDD | OOS CAGR | Entries | Pos folds (5) |
|--------|------------:|-------------------:|----------:|---------:|--------:|--------------:|
| SPY    | +0.32       | **+0.23**          | -27.7 %   | +2.05 %  | 118     | 5/5           |
| QQQ    | +0.37       | **+0.41**          | -21.3 %   | +5.31 %  | 88      | 3/5           |
| IWM    | -0.10       | **-0.06**          | -40.5 %   | -1.77 %  | 103     | 1/5           |
| AAPL   | +0.17       | **+0.06**          | -28.0 %   | -0.23 %  | 108     | 4/5           |

Baselines on the SPY panel (same window, same fees): BBReversion 0.26,
SmaCrossover 0.31, Donchian 0.13, BuyHold 0.41. VIXPanic clears
BBReversion / SmaCrossover / Donchian on SPY full-sample Sharpe but
falls short of straight buy-and-hold. On all four symbols, the OOS
Sharpe is well below the 1.0 hurdle in criterion 1.

## 5 · Why it failed each acceptance criterion

### 5.1 Criterion 1 (OOS Sharpe >= 1.0): **FAIL** on all four symbols.

Best OOS Sharpe is QQQ at +0.41 — less than half the hurdle. Parameter
neighbourhood spread is 77 % – 215 % of the centre cell Sharpe, well
above the 30 % stability cap.

The 5-fold expanding walk-forward shows the strategy is *consistent
but weak*: SPY has 5/5 positive folds with mean Sharpe +0.32 and AAPL
has 4/5 positive folds. The signal exists; it is just under-powered
for the cost-of-trading hurdle on a single equity in isolation.

### 5.2 Criterion 2 (|corr| < 0.4 vs existing): **FAIL** on SPY and QQQ.

| Symbol | corr w/ BBReversion | corr w/ SmaCrossover | corr w/ Donchian |
|--------|--------------------:|---------------------:|-----------------:|
| SPY    | 0.71                | 0.30                 | 0.05             |
| QQQ    | 0.68                | 0.22                 | 0.07             |
| IWM    | 0.41                | 0.20                 | 0.04             |
| AAPL   | 0.49                | 0.23                 | 0.04             |

The 0.7 correlation with BBReversion is the killer. Both strategies
fire on the same kind of event (price drop + uptrend + mean-revert
exit) — they just see it through different lenses. VIX spikes co-occur
with SPY's own Bollinger lower-band breaches because both are
proximate consequences of the same fear-burst. The entries land on
overlapping days; the equity curves move together.

The IWM 0.41 / AAPL 0.49 against BBReversion are barely above the cap,
but those symbols' standalone performance is too weak (criterion 1
fails) to make the diversification argument meaningful.

### 5.3 Criterion 3 (strong regime + economic story): **PARTIAL PASS**.

Regime breakdown on SPY (full sample, default params):

| Regime                  | Sharpe | TotRet  | MaxDD   |
|-------------------------|-------:|--------:|--------:|
| 1998-1999 late dotcom   | +1.30  | +15.2 % |  -2.4 % |
| 2000-2002 dotcom bust   | +0.22  |  +3.5 % | -10.5 % |
| 2003-2007 housing bull  | +0.33  |  +9.1 % |  -8.1 % |
| 2008 GFC                |  0.00  |   0.0 % |   0.0 % |
| 2009-2014 recovery      | +0.32  | +16.7 % | -19.9 % |
| 2015-2018 low-vol bull  | +0.48  | +13.5 % | -13.8 % |
| 2019 calm               | **+1.50** | +11.9 % |  -4.5 % |
| 2020 COVID              | **-0.43** | -14.1 % | -27.7 % |
| 2021 to 2021-Q1         | **+3.13** |  +7.2 % |  -2.0 % |

The story IS coherent: VIX-panic-fade works in **calm bull regimes**
with localised vol spikes that mean-revert quickly (1998-99 late
dotcom; 2019; 2021-Q1 — Sharpe 1.3 / 1.5 / 3.1 respectively). It
**fails in regime breaks** where a vol spike marks the *start* of a
sustained move and the 200-DMA filter is too slow to react (2020 COVID
Sharpe -0.43). It correctly **sits flat in 2008 GFC** (trend filter
blocks all entries — Sharpe 0.00, MaxDD 0.0 %).

This is the *desired* behaviour of a regime-conditioned mean-reversion
sleeve, and the in-regime numbers are strong. But three good regimes
out of nine is not the "strong, distinct, repeatable" regime edge the
criterion asks for.

### 5.4 Connors price-rebound exit — broke worse, not better.

A natural refinement: exit on equity rebound rather than on VIX decay
(VIX is sticky for weeks after price has bottomed). Implemented as the
``exit_window`` parameter (exit when ``close > SMA(close, exit_window).shift(1)``).
With ``exit_window = 5`` (Connors's published value):

| Symbol | Full Sharpe (z-decay) | Full Sharpe (+ price-MA exit) |
|--------|----------------------:|------------------------------:|
| SPY    | +0.32                 | +0.18                         |
| QQQ    | +0.37                 | +0.18                         |
| IWM    | -0.10                 | -0.01                         |
| AAPL   | +0.17                 | 0.00                          |

Worse on SPY/QQQ, near-flat on IWM/AAPL. The price-MA fires on the
day-after-entry bounce and cuts the multi-day mean-reversion short.
Connors's original VXstretch publishing used a different (and longer)
entry trigger (2-day RSI extremes plus VIX deviation), and his price
exit was calibrated to that entry's holding distribution. Just adding
the price exit on top of a z-score entry doesn't compose.

The price-MA exit is kept in the codebase as an opt-in (default
``exit_window = 0`` = disabled). Not a real strategy variant.

### 5.5 IWM and AAPL are the weakest — economic sanity check.

VIX is implied vol on the S&P 500. By construction, the cleanest fit
is SPY (which tracks SPX); QQQ (Nasdaq-100) is a second-best because
it has its own VXN; IWM (Russell 2000) has its own RVX. Single stocks
have idiosyncratic vol surfaces and only loosely track VIX.

The empirical pattern matches the priors exactly: SPY > QQQ > AAPL ~ IWM
in both Sharpe and consistency. This is reassuring evidence that the
signal mechanism is real — it is just too weak to clear the absolute
hurdle. It is *not* a case of the strategy working "for the wrong
reason".

## 6 · What would change the answer

1. **Different signal timing — VIX peak detection.** Wait for VIX to
   peak *and start declining* before entering, rather than entering on
   the initial z-score breach. Entry condition becomes
   ``vix_z[t] > z_long AND vix_z[t] < vix_z[t-1] AND trend_ok``. This
   delays entries by 1-5 days, mechanically reducing overlap with
   BBReversion (which fires on the same day as the price-band breach).
   Conjecture: drops |corr| with BB below 0.4, criterion 2 passes.

2. **Different signal type — VIX 1-day return spike.** Use the
   one-day VIX percentage change as the trigger (``vix_dr > 0.15``)
   rather than a long-window z-score. Captures the panic *moment*
   rather than the panic *level*. Independent timing from BB Reversion.

3. **Cross-asset filter — VIX/VIX3M term structure.** Add a contango/
   backwardation gate. Enter long-equity only when the VIX-9D / VIX
   curve has flipped into backwardation (front-vol > 3M vol). Captures
   the genuine vol-curve inversion that signals dislocation. Requires
   VIX9D / VIX3M data — not currently in the sandbox allowlist.

4. **2021-04 → 2026 data.** The Lean dataset ends 2021-03-31. The
   2022 bear, 2023 recovery, and 2024-25 cycle high are exactly the
   regimes that test whether VIXPanic generalises forward. Without
   them, every conclusion above is on a 23-year window that ends
   *before* the most relevant out-of-sample period.

5. **Different traded asset — VIX itself, short-side.** A mean-revert-
   on-VIX strategy (sell VIX when z-score is extreme high) would have
   the inverse exposure: collect the variance premium directly rather
   than through SPY. Needs short support in the engine.

6. **Combined sleeve with BBReversion at portfolio level.** Even
   with 0.7 correlation, a 50/50 mix of VIXPanic + BBReversion on SPY
   could have lower variance than either alone if their *idiosyncratic*
   risk is uncorrelated even though their systematic risk overlaps.
   That is a portfolio-construction question, not a single-asset
   strategy question. Out of scope here; worth a follow-up note.

## 7 · Files added / modified

```
src/quant/strategy/vix_panic.py    (+200)   strategy implementation
tests/test_vix_panic.py            (+250)   14 unit tests
research/data_loader.py            (+62)    fetch_lean_equity + merge_with_vix
research/vix_panic_backtest.py     (+280)   validation harness
research/rejected/vix_panic.md     (this)   rejection note
research/data/*.parquet            (cached) SPY/QQQ/IWM/AAPL/VIX OHLC
```

No existing strategy files were modified. The new ``fetch_lean_equity``
+ ``merge_with_vix`` helpers in ``research/data_loader.py`` are
generally useful and are preserved on this branch for future agents.

## 8 · Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_vix_panic.py -q
uv run mypy src/quant/strategy/vix_panic.py
uv run python research/vix_panic_backtest.py
```

The first run pulls ~6 small CSVs / zips from ``raw.githubusercontent.com``
(< 1 MB total) and caches them under ``research/data/``. Subsequent runs
are fully offline.
