# TSMomentum — Time-Series Momentum (AQR) — REJECTED

**Author**: agent/research-2026-05-31-tsmomentum
**Status**: rejected — does not clear the acceptance bar on traditional
markets available in this sandbox. Code and tests remain on the branch
so a future agent with equity OHLC access can re-validate without
re-implementing.

## 1 · What was tried

Implemented the canonical Moskowitz-Ooi-Pedersen (2012) "Time Series
Momentum" strategy as a `PortfolioStrategy` subclass at
`src/quant/strategy/tsmomentum.py` (+12 unit tests at
`tests/test_tsmomentum.py`, all passing). Mechanism:

  - Per-asset signal = sign of past *lookback*-bar return
    (default 252 ≈ 12 trading months).
  - Per-asset raw weight = `target_vol / realized_vol` (60-day rolling
    annualized stdev), gated to zero unless signal > 0 (long-only).
  - Cap per asset at `max_weight = 0.5`, normalize sum-of-weights to
    ≤ 1 (long-only no-leverage contract).
  - Optional skip-month (`skip` parameter) for the Asness 12-2 variant.
  - Rebalance every `rebalance_days` bars (default 5).

Added the `TSMomSignal` factor to `src/quant/alpha/price_vol.py` so the
sign-of-return signal is reusable in other strategies. Also extended
`research/data_loader.py` with `fetch_fx` and `fetch_commodity` helpers
for the FRED H.10 and EIA daily series mirrored on GitHub by
datahub.io — these are the **only** traditional-market daily OHLC
sources we found accessible inside the sandbox's
`raw.githubusercontent.com`-only allowlist.

## 2 · Why TSMOM on FX specifically?

Per the round-31 brief: the agent sandbox blocks all hosts except
`raw.githubusercontent.com`, which rules out yfinance / Alpaca / ccxt
and therefore SPY / QQQ / AAPL daily OHLC. The traditional-market
instruments we *can* fetch via the allowlist are:

  - 6 FRED H.10 FX rates daily through 2026-05-22 (EUR, JPY, GBP, CHF,
    CAD, AUD vs USD), via `datasets/exchange-rates`.
  - WTI / Brent / natural gas daily through 2026-05-26, via
    `datasets/oil-prices` and `datasets/natural-gas`.
  - VIX daily, via `datasets/finance-vix` (excluded — VIX has no
    drift, so momentum is mechanically meaningless on it).

A 6-FX + WTI panel is a defensible "traditional markets" set —
FX and oil are core CTA instruments, and the FRED dataset goes
through last week. It is also a fair test of TSMOM: the Moskowitz
paper's universe includes 9 currencies and 24 commodities, so this
panel is a thinned but representative cousin of the original.

## 3 · Headline numbers (traditional 6-FX + WTI panel)

Window 2019-01-02 → 2026-05-22, 1928 business days. Fees 2 bps,
annualization 252.

### 3.1 Default parameters (lookback=252, vol_window=60, target_vol=0.10, rebalance_days=5)

| Window | Sharpe | CAGR  | MaxDD  |
|--------|-------:|------:|-------:|
| Full sample | 0.21 |  +0.9% | -16.4% |
| In-sample (70%) | 0.33 |  +2.2% | -15.4% |
| **Out-of-sample (30%)** | **-0.01** |  -0.4% | -12.6% |

Full-sample Sharpe of 0.21 is essentially noise. The IS/OOS spread
(0.33 → -0.01) is not catastrophic — but the OOS number is the only
one that matters for acceptance, and it is flat.

### 3.2 Per-asset OOS Sharpe (single-instrument, vol-targeted, 70/30 OOS)

| Asset | full Sharpe | OOS Sharpe | OOS MaxDD |
|-------|------------:|-----------:|----------:|
| EUR   |  0.13 | -0.34 |  -8.2% |
| JPY   |  0.45 | -0.15 | -14.6% |
| GBP   |  0.15 | -0.96 |  -7.2% |
| CHF   | -0.09 | -0.76 |  -9.0% |
| CAD   | -0.08 | -0.27 |  -7.3% |
| AUD   |  0.21 | -0.10 | -11.1% |
| WTI   |  0.07 | +0.24 |  -7.5% |

No instrument clears criterion 1's 1.0 OOS Sharpe bar; the best
single OOS reading is WTI at +0.24.

### 3.3 Expanding walk-forward (5 contiguous OOS folds, no parameter tuning)

| Fold | Window                | Sharpe | CAGR  | MaxDD |
|------|-----------------------|-------:|------:|------:|
| 1    | 2020-07-15 → 2021-09-14 |  0.61 |  +5.2% |  -5.9% |
| 2    | 2021-09-15 → 2022-11-16 |  **1.51** | +12.4% |  -5.5% |
| 3    | 2022-11-17 → 2024-01-17 | -0.35 |  -3.1% | -11.7% |
| 4    | 2024-01-18 → 2025-03-20 | -0.28 |  -1.9% |  -7.3% |
| 5    | 2025-03-21 → 2026-05-22 |  0.18 |  +1.3% |  -8.7% |

2/5 folds positive, 3/5 negative. Fold 2 (which catches the entirety
of the 2022 Fed-hiking USD rally) is the only standout. The strategy
is **not** stable across folds.

### 3.4 Parameter grid (lookback × vol_window, Sharpe full-sample)

```
vol_window     30    60    90
lookback
126          0.21  0.20  0.23
189          0.08  0.01 -0.01
252          0.22  0.21  0.24   ← default
315          0.09  0.07  0.10
378          0.21  0.19  0.20
```

Spread of -0.01 to +0.24. Every reading is barely above zero. There
is **no** parameter region where the strategy delivers a
distinguishably positive Sharpe — it is essentially flat across the
entire surface. This is the cleanest single diagnosis: **the alpha
isn't there on this panel**, regardless of how the knobs are turned.

### 3.5 Regime breakdown (default params)

| Regime          | Sharpe | CAGR   | MaxDD   |
|-----------------|-------:|-------:|--------:|
| 2019            | -1.75  |  -1.1% |  -1.1%  |
| 2020-COVID      | -1.18  |  -8.6% | -14.9%  |
| 2021-bull       |  **+1.38**  | +14.4% |  -5.9%  |
| 2022-hawk-bear  |  **+1.11**  |  +9.2% |  -8.0%  |
| 2023-recovery   | -0.81  |  -6.4% | -11.7%  |
| 2024            |  +0.85 |  +5.2% |  -7.3%  |
| 2025-now        | -0.16  |  -2.0% | -11.6%  |

The "bull rally + USD strengthens on hikes" regimes (2021-22) are
strong; the V-shape (2020) and the chop (2023, 2025) are weak. This
is the *correct* behaviour theoretically — TSMOM is a regime-
conditional strategy — but the proportion of regime where it works
isn't enough to flatten an aggregate-positive OOS Sharpe.

### 3.6 Correlation against existing strategies (daily equity-curve returns)

|                  | TSMomentum | TrendFollowing | RiskParity | CSMomentum |
|------------------|-----------:|---------------:|-----------:|-----------:|
| TSMomentum (this)|    1.00    |     0.32       |    0.71    |    0.59    |
| TrendFollowing   |    0.32    |     1.00       |    0.30    |    0.58    |
| RiskParity       |    0.71    |     0.30       |    1.00    |    0.42    |
| CSMomentum       |    0.59    |     0.58       |    0.42    |    1.00    |

Only against **TrendFollowing** does TSMomentum sit cleanly under the
0.4 hurdle (corr 0.32). Against RiskParity (corr 0.71) it overlaps
substantially — both are vol-weighted long-only baskets. Against
CSMomentum (corr 0.59) it overlaps on the broader "follow up
trends" mechanism. Average correlation is ~0.54 — does not clear
criterion 2 in the spirit it is meant.

### 3.7 Crypto cross-check (not part of acceptance, but reported)

BTC + ETH panel, 2019-01-01 → 2026-05-22, fees 10 bps, annualization 365:

| Window | Sharpe | CAGR  |
|--------|-------:|------:|
| IS (70%) |  1.42 | +22.7% |
| OOS (30%) | -0.11 |  -3.0% |

Strong IS thanks to the 2019-2023 vertical bull run; OOS deteriorates
in the 2024-2026 chop. This is the same survivorship-bias-on-a-
rocketship problem the round-31 brief explicitly warned against.

## 4 · Why this fails — root cause

1. **FX trends are weaker than equity / commodity trends.** Moskowitz-
   Ooi-Pedersen's published TSMOM Sharpe on their 9-currency basket
   was ~0.5, versus ~0.9 on the equity-index basket. Our 6-FX subset
   produces an even lower Sharpe (~0.2) because (a) we lost three
   currencies (NZD, NOK, SEK), (b) the 2019-2026 window includes
   two structural breaks (COVID, Fed pivot), and (c) the **long-
   only constraint** drops about half the available signal — TSMOM's
   short side typically contributes ~40-50% of the Moskowitz Sharpe.

2. **Long-only kills FX momentum specifically.** On a single FX
   pair, USD strengthening for 12 months says nothing about whether
   to be "long the foreign currency" or "long the dollar". Long-
   only means we can only express the bullish-of-foreign view, so
   half the signal-bearing regimes (USD strengthening) trade us
   into cash, not against. A long/short variant would capture the
   2022 USD-rally cleanly; long-only catches a clipped slice.

3. **PortfolioStrategy contract is binding.** The ABC's docstring
   says "each row sums to ≤ 1.0 (long-only; leverage not supported)".
   To do long-short cleanly we would need either a new ABC or a
   parallel `LongShortPortfolioStrategy` class — out of scope for a
   single-strategy round. The architectural change is the correct
   fix, not a hack to this strategy.

4. **The 7-asset panel is too thin for inverse-vol diversification.**
   AQR's TSMOM works partly because diversifying across 58
   instruments dampens any single asset's noise. With 7 assets
   (and only 6 once WTI's idiosyncratic crashes are smoothed), the
   inverse-vol portfolio is dominated by the lowest-vol asset
   (typically EUR or CHF) and the diversification benefit is muted.

## 5 · Why this is not "noise-driven" — the implementation is correct

The Sharpe surface in §3.4 is flat across **every** parameter
combination tested. The signal mechanism is the literature-standard
formulation, the causality has a unit test that proves no
look-ahead, and the strategy correctly responds in all corner
tests (vol scaling, skip-month, eligibility, sum-≤-1). The 12 unit
tests all pass:

```
$ uv run pytest tests/test_tsmomentum.py -q
............                                                             [100%]
12 passed in 4.86s
```

This is not "we wrote a buggy strategy and it didn't work". It is
"we wrote the canonical AQR-style implementation and the panel that
is available to us inside the sandbox doesn't support its acceptance".

## 6 · What would change the verdict

In approximately decreasing order of impact:

1. **Equity OHLC access** (SPY, QQQ, AAPL, IWM, individual sectors).
   The TSMOM literature's strongest evidence is on equity indices.
   Re-validating this *exact same code* on a 10-asset US-equity-
   index panel is the natural next test. Sandbox allowlist
   extension required — see `research/meta/2026-05-07-bottlenecks.md`.

2. **Long-short via a new `LongShortPortfolioStrategy` ABC.** This is
   the structural change that doubles the addressable signal on every
   asset class TSMOM operates on. Probably a 100-line PR (ABC +
   small change to `portfolio_engine.py` to allow signed weights with
   abs-sum ≤ leverage cap).

3. **A 20-30 instrument futures panel** (equity indices, fixed
   income, FX, commodities) — the Moskowitz universe. Requires
   either futures data via a new vendor or aggregation of multiple
   public CSVs. Worth roughly the same effort as equity-OHLC access.

4. **A multi-horizon signal blend** (1M + 3M + 12M) per AQR's
   published variant. Half-line code change; probably worth ~0.1
   Sharpe given the noise we are seeing — not enough on its own.

## 7 · Files touched on this branch

```
src/quant/strategy/tsmomentum.py    (+207)   new strategy
src/quant/alpha/price_vol.py        (+34)    + TSMomSignal factor
tests/test_tsmomentum.py            (+253)   12 unit tests, all green
research/data_loader.py             (+62)    + fetch_fx, fetch_commodity
research/tsmomentum_backtest.py     (+409)   validation harness
research/data/*.parquet             (cached) FX, WTI, BTC, ETH
research/rejected/tsmomentum.md     (this file)
```

The strategy code remains in `src/quant/strategy/` on this branch
intentionally — it's a correct, tested, mypy-clean implementation
of the canonical AQR-style TSMOM, and any future round with equity
data should be able to `git checkout agent/research-2026-05-31-tsmomentum
-- src/quant/strategy/tsmomentum.py tests/test_tsmomentum.py` and
re-validate without re-implementing.

## 8 · Reproduce

```bash
uv sync --extra dev --extra backtest --extra app
uv run pytest tests/test_tsmomentum.py -q
uv run mypy src/quant/strategy/tsmomentum.py src/quant/alpha/price_vol.py
uv run python research/tsmomentum_backtest.py
```

First run pulls ~5 small CSVs from `raw.githubusercontent.com`
(< 5 MB total) and caches them under `research/data/`. Subsequent
runs are fully offline.
