# TSMomentum (Time-Series Momentum, Moskowitz-Ooi-Pedersen 2012) on FX

**Decision**: REJECT for promotion. Implementation, tests, and infrastructure
land on `agent/research-2026-06-20-tsmom` for future re-use, but the
strategy does **not** meet acceptance criteria on traditional markets.

**Date**: 2026-06-20.
**Author / agent**: Claude Code, opus-4-7.
**Branch**: `agent/research-2026-06-20-tsmom`.
**Primary validation universe**: EURUSD (2000→2026), GBPUSD (2000→2026),
USDJPY (2000→2026). All from FRED H.10 via `datasets/exchange-rates`
on GitHub-raw (the only equity-/FX-class daily price source we
identified inside the sandbox allowlist; SPY / AAPL / QQQ remain
unreachable as documented in `research/meta/2026-05-07-bottlenecks.md`).

## What was tried

The Moskowitz-Ooi-Pedersen (2012) "Time Series Momentum" rule, applied
per-asset:

  - `state_t = sign(P_{t-1} / P_{t-1-L} - 1)` with `L = 252` daily bars
    (≈ 12 months) as the canonical horizon.
  - Symmetric long/short. Vol-targeted position sizing via
    `weight = state · σ_target / σ_realized`, capped at ±1, with
    `σ_target = 10%` annualised and 60-day realised vol.
  - Causal execution: decision at t executes at t+1.
  - Fees: 2 bps per side (interbank FX spread proxy).

Three layers were exercised:

  1. Each pair standalone, walk-forward 70/30 + 5-fold expanding window.
  2. A lookback × deadband parameter sweep (lookback ∈ {63, 126, 252,
     378, 504}; deadband ∈ {0, 25} bps).
  3. An off-line FX-6 multi-horizon ensemble (EUR, GBP, JPY, AUD, CHF,
     CAD with 3/6/12-month lookbacks averaged) to check whether wider
     diversification rescues the result — this is the *canonical*
     Moskowitz construction.

## Results (traditional market anchor)

The numbers below are after-cost on standalone-pair backtests. All
parameters are the literature defaults; no in-sample tuning of any kind.

| Pair    | Full Sharpe | OOS Sharpe (70/30) | 5-fold mean Sharpe | OOS MaxDD |
|---------|-------------|--------------------|--------------------|-----------|
| EURUSD  |     +0.11   |       −0.04        |       +0.12        |  −22.9 %  |
| GBPUSD  |     +0.18   |       +0.03        |       +0.30        |  −24.1 %  |
| USDJPY  |     +0.34   |       +0.15        |       +0.23        |  −18.1 %  |
| FX-3 EW |     ~0.20   |       +0.08        |       —            |  −16.7 %  |

The FX-6 multi-horizon ensemble (3/6/12-month averaged across six pairs,
the textbook Moskowitz construction) returned full-sample Sharpe **+0.07**
and 70/30 OOS Sharpe **−0.30** — *worse* than the equal-weight three-pair
single-lookback version on the post-2018 OOS window.

Parameter stability:
  - USDJPY lookback sweep: Sharpe span [+0.07, +0.34], peak at 252 (the
    canonical horizon). Spread = 166% of the mean — clearly unstable.
  - EURUSD lookback sweep: Sharpe span [−0.13, +0.19]. Spread = 592% of
    the mean — pure noise; the canonical 252 setting is at +0.11 with
    no economic separation from the other windows.

## Why it fails

**This is exactly what the post-publication literature predicts.**

  - Moskowitz-Ooi-Pedersen (2012) studied 58 instruments across
    equities, bonds, FX *and* commodities, 1985 → 2009. Their
    diversified portfolio Sharpe ≈ 1.25 came from broad asset-class
    breadth; the FX *bucket alone* Sharpe in that paper is ≈ 0.4, and
    that already includes ~20 currency pairs.
  - Hurst-Ooi-Pedersen (2017) "A Century of Evidence on Trend-Following
    Investing" documents that the FX leg of trend strategies decayed
    sharply post-2009 — central-bank forward guidance, QE, and
    zero-rate forward curves dampened the rate-differential trends that
    TSMOM monetises in FX. Industry trend-following funds (AQR
    Time-Series Momentum, Man-AHL, SocGen CTA index) have had FX
    contributions near zero for the entire post-GFC decade.
  - The expanding 5-fold walk-forward on EURUSD shows exactly this
    pattern: folds 1-4 (2001 → 2021) are slightly positive (mean Sharpe
    +0.21); fold 5 (2021 → 2026) is **−0.34**. Same story on USDJPY:
    fold 3 (2011 → 2016) was +1.12, surrounded by flat-to-negative
    neighbours.

In short: FX-only TSMOM lives or dies with the *cross-section* of the
rest of the asset class universe. With three to six FX pairs and no
bonds / commodities / equities to absorb the FX leg's drawdowns, the
strategy underperforms its own theoretical Sharpe in the post-2013 OOS
period.

Against the explicit acceptance criteria the task spelled out:

  - Criterion 1 (OOS Sharpe ≥ 1.0 + MaxDD ≤ 30% + param stable): **FAIL** on
    all three pairs (best OOS = +0.15). USDJPY does clear MaxDD ≤ 30%
    on OOS but not Sharpe.
  - Criterion 2 (correlation with existing strategies < 0.4 in
    traditional markets): TRUE in absolute terms (|corr| with SMA /
    BB / BuyHold all under 0.3) — but the spirit of "diversification
    value" is "decent standalone Sharpe AND low correlation". A
    near-zero-Sharpe series with low correlation does not add expected
    return to the portfolio; it just adds noise. **FAIL on spirit.**
  - Criterion 3 (strong regime performance with clean economic story):
    USDJPY 2022 hike cycle = +1.38 Sharpe, +14.9% return, −9.6% DD,
    with a textbook macro story (Fed front-loaded hikes, BOJ stayed at
    -0.10%, USDJPY ran from 115 to 150 → TSMOM caught the move). But
    the surrounding regimes (2020 COVID = −1.05, 2021 reflation =
    −0.35, 2025 dollar weakening = −0.10, 2026 YTD = −0.78) more than
    erase that one-regime win. **FAIL on robustness.**

## Conditions under which retry is worth it

  1. **Wider asset-class universe.** Bonds (TLT, 10Y futures), commodities
     (WTI, gold), and equities (SPY, QQQ, EM index) added to the FX
     basket would restore the Moskowitz construction. The sandbox today
     blocks every equity- and bond-OHLC vendor (yfinance, Stooq, FRED
     graph CSV, Alpaca). An allowlist extension covering even *one*
     equity-OHLC host would lift TSMOM into the testable region.
  2. **Carry-overlay rule.** AQR's production TSMOM combines a sign-of-
     return rule with a carry-tilt (high-yielding currencies get a
     positive bias). Without daily short-rate data (Fed Funds, ECB
     deposit rate, BoJ overnight) we can't replicate this inside the
     sandbox, but the combination is documented in Asness-Moskowitz-
     Pedersen (2013) to add Sharpe 0.3-0.5 to plain TSMOM.
  3. **Vol-of-vol filter.** Hurst-Ooi-Pedersen (2017) section 5 shows
     that the worst TSMOM drawdowns concentrate during regime
     transitions (vol expansion). A simple gate — skip new entries when
     realised vol is in the top decile — adds ~0.2 Sharpe in their
     sample. Could be tried on FX-only as a marginal improvement.

## What was kept on the branch

Despite the rejection, several pieces are infrastructure that will
benefit any future strategy round and are committed on this branch:

  - `src/quant/strategy/tsmom.py` — TSMomentum (symmetric long/short
    sign-of-return strategy) with deadband, long-only mode, target-state
    helper. mypy-clean, ruff-clean, 16 unit tests.
  - `tests/test_tsmom.py` — full causality / lookahead / dtype / math
    test battery mirroring `test_bb_reversion.py`.
  - `research/data_loader.py::fetch_fx(pair)` — wraps the FRED H.10
    `datasets/exchange-rates` CSV, normalises EUR/GBP/AUD/NZD to
    standard "USD per foreign" quoting orientation. Supports 9 majors.
    First daily FX data source available inside this sandbox.
  - `research/tsmom_backtest.py` — long/short equity simulator with
    vol-targeted sizing, walk-forward (70/30 + expanding), regime
    breakdown, parameter sweep, correlation matrix vs SmaCrossover /
    BBReversion / BuyHold. Reusable for any future symmetric-state
    strategy.

## Tests, lints, types

```
uv run pytest -q          # 80 tests, all green (64 existing + 16 new)
uv run ruff check .       # clean
uv run mypy src           # 26 pre-existing errors in alpaca code only;
                          # tsmom.py is clean.
```

No existing strategy code was modified.
