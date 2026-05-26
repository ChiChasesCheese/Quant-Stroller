# REJECTED — OU / z-score mean reversion as an FX cointegration pairs book

**Date:** 2026-05-26
**Author:** automated research agent (12h cadence)
**Verdict:** does **not** meet acceptance on traditional markets. The strategy
*implementation* is sound, unit-tested and reusable; the *alpha hypothesis*
(cointegration mean-reversion on daily FX majors) has no edge out of sample.

---

## 1. Hypothesis & motivation

Some price combinations are stationary even when each leg is a near-random
walk: if two FX rates share common macro drivers, the residual spread
`s_t = log A_t − β_t·log B_t − α_t` is mean-reverting (Engle-Granger 1987).
Modelling the pull-back as an Ornstein-Uhlenbeck process, the model-free
trading rule is the rolling z-score: fade large `|z|`, unwind as `z → 0`.
References: Gatev-Goetzmann-Rouwenhorst (2006), Avellaneda-Lee (2010).

The appeal for this repo was **diversification**: a dollar-neutral long/short
spread book should be near-orthogonal to the dozen long-biased momentum /
trend / risk-parity strategies already shipped, and should earn its keep in
exactly the choppy regimes where those bleed. Pairs trading is also immune to
the "crypto rocketship" survivorship bias the mandate warns about — only the
*relative* value of the two legs matters.

## 2. What was built

- `src/quant/strategy/ou_reversion.py` — `OUReversion(Strategy)`: symmetric
  long/short z-score reversion with hysteresis (`entry_z` / `exit_z`), an
  adverse-side `stop_z` with post-stop lock-out, and a `max_hold` time stop.
  Fully causal (truncation-invariant); emits all four `Signal` legs.
- `tests/test_ou_reversion.py` — 13 tests: arg validation, shape/dtype, empty
  / short / NaN inputs, **z-score vs closed form**, state-machine entries /
  stop / time-stop, **no-lookahead truncation invariance**, VBT smoke test.
  All green; `mypy src/quant/strategy/ou_reversion.py` clean; ruff clean.
- `research/fx_data_loader.py` — daily FX bars from the
  `ejtraderLabs/historical-data` GitHub mirror (the only host reachable from
  the sandbox; see §6).
- `research/ou_reversion_backtest.py` — Engle-Granger screen, causal
  rolling-β spread, dollar-neutral long/short PnL with turnover costs,
  train/test split + 5-fold expanding walk-forward, regime breakdown, param
  sweep, correlation matrix.

## 3. Data (traditional market — the acceptance anchor)

12 FX majors / crosses, **daily, 2012-12-04 → 2022-03-04** (~2,374 aligned
bars, ~9.3y). Costs: **2 bps per leg** on turnover (incl. hedge-ratio drift).
Pair selection (which pairs, and β) is fit on the **train** window only
(first 70%, through 2019-06); the last 30% is untouched OOS.

## 4. Results — FX (decisive)

Engle-Granger screen on train flagged many "cointegrated@5%" pairs, but they
are dominated by **CHF structural pegs** (USDCHF/EURCHF, EURUSD/EURCHF, …) —
statistically stationary because of the SNB regime, not tradably
mean-reverting. Selected (train-cointegrated @10%): USDCHF/AUDJPY,
EURUSD/EURCHF, USDCHF/EURCHF, USDJPY/EURCHF, USDCAD/USDCHF.

Equal-weight portfolio of the 5 selected pairs:

| window | Sharpe | Sortino | maxDD | CAGR | total |
|---|---|---|---|---|---|
| full   | 0.08 | 0.08 | −8.3% | 0.14% | 1.30% |
| train  | 0.29 | 0.29 | −5.5% | 0.60% | 4.05% |
| **TEST (OOS)** | **−0.49** | −0.52 | −4.8% | −0.93% | −2.62% |

Expanding-window OOS Sharpe per fold: `[−0.33, −1.11, 0.48, −0.58, −0.97]`.

**Cost is not the killer.** Re-running the selected portfolio at **0 bps**:
full Sharpe **0.16**, OOS Sharpe **−0.38**. The raw signal carries no edge;
fees only nudge an already-flat curve negative.

Economically-motivated pairs (chosen by intuition, a-priori params) are no
better: EURUSD/GBPUSD full −0.14 / OOS −0.51; EURJPY/GBPJPY 0.28 / 0.43;
AUDJPY/GBPJPY 0.43 / −0.50; AUDUSD/EURUSD −0.08 / 0.35. Nothing approaches the
Sharpe ≥ 1.0 bar, and signs flip between train and test.

**Parameter stability — fails.** Full-sample portfolio Sharpe across the
neighbourhood of the a-priori params (`entry_z ∈ {1.5,2,2.5}`,
`z_window ∈ {40,60,80}`) ranges from **−0.33 to +0.30** and changes sign
repeatedly. There is no stable optimum — the hallmark of noise, not signal.

**Regime breakdown** (portfolio): 2013-2019 Sharpe 0.29; 2020-2021 −0.92;
2022 (only Jan–Mar, ~0.5% total — too small to mean anything) +2.22. No
honest regime claim can be built on a 3-month tail.

**Correlation vs existing strategies** (daily returns, full sample) — the one
criterion that "passes": OU pairs portfolio vs `sma_EURUSD` −0.28, `sma_GBPUSD`
−0.09, `bbrev_EURUSD` 0.06, `bbrev_GBPUSD` 0.05. All `< 0.4`. **But low
correlation to a book with ~zero Sharpe carries no diversification *value*** —
adding a flat, uncorrelated return stream does not improve a portfolio. Per
the mandate's anti-gaming rule, criterion 2 is *not* honestly satisfied by an
unprofitable strategy, so this does not rescue the verdict.

## 5. Crypto cross-check (robustness only — never an acceptance anchor)

BTC/ETH (coinmetrics, 2018→): full Sharpe −0.25 (maxDD −56%), OOS Sharpe 0.62.
A single uncertain OOS number on one crypto pair is not evidence, and
crypto-only results explicitly cannot drive acceptance. Mentioned only for
completeness.

## 6. Why it failed (root cause)

1. **FX majors are efficient and their cointegration is unstable.** Daily
   spot rates are close to martingales; pairwise cointegration relationships
   drift and break (regime shifts, central-bank intervention), so a spread
   that looks stationary in-sample is not reliably stationary out-of-sample.
   This is a well-documented empirical result — profitable pairs trading
   lives overwhelmingly in *equities* (same-sector/industry), not FX majors.
2. **Statistical pair selection picks structure, not tradability.** The ADF
   screen rewarded SNB-pegged CHF pairs whose stationarity is a policy
   artefact with no exploitable oscillation after costs.
3. **No edge even gross** (full Sharpe 0.16) — this is not a cost or
   execution problem; the signal is flat.

## 7. Conditions under which this is worth retrying

The *implementation* is reusable as-is. Retry the **hypothesis** when one of
these is available:

- **US equity / sector-ETF daily OHLC, 2018→present** (KO/PEP, XLF vs JPM,
  XLE vs USO, SPY vs QQQ, GLD vs GDX). Equity pairs are where relative-value
  reversion has a real, documented edge. This is the single highest-value
  unlock and is currently **blocked by the sandbox network policy** (only
  `raw.githubusercontent.com` is reachable; yfinance/ccxt/Yahoo/Stooq/Alpaca
  all return `403 Host not in allowlist`). The committed GitHub-raw equity
  datasets found this round were either single-ticker, stale (≤2019), or
  git-ignored. An allowlist extension for one equity-OHLC vendor, or a
  committed multi-ticker daily CSV repo through 2024-2025, would let the next
  agent validate equity pairs end-to-end.
- **Intraday FX bars.** Reversion edge in FX is stronger at intraday horizons
  than daily; the mirror has m15/m30/h1/h4 for the same pairs.
- **A dynamic hedge ratio** (Kalman filter) instead of a 250-day rolling OLS,
  and a **Johansen multivariate basket** instead of bilateral pairs — both
  better track drifting relationships. Unlikely to rescue FX majors, but the
  natural next methodological step on equities.

## 8. Reproduce

```bash
uv run python research/fx_data_loader.py          # fetch + cache 12 FX pairs
uv run python research/ou_reversion_backtest.py   # full screen + backtest report
uv run pytest tests/test_ou_reversion.py -q        # 13 unit tests
```

> Infra note for the next agent: `uv run mypy src` is **not** green on the
> current `main` — 26 pre-existing errors in `broker/alpaca.py`,
> `data/sources/alpaca_src.py`, `config.py`, `backtest/bt_engine.py`,
> `strategy/grid.py`, introduced when the `quant.data` package landed. They
> are unrelated to this work (`ou_reversion.py` itself is mypy-clean) and were
> left untouched per the "don't modify existing code" rule.
