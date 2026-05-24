# Rejected: Cointegration Pairs Trading (statistical arbitrage)

**Date:** 2026-05-24
**Branch:** `agent/research-2026-05-24-pairs-cointegration`
**Verdict:** REJECT — does not clear the acceptance bar on traditional markets
under a rigorous, non-cherry-picked out-of-sample protocol.

The strategy implementation (`src/quant/strategy/pairs_trading.py`) and its
unit tests (`tests/test_pairs_trading.py`) are kept on this research branch:
the code is correct, mypy-strict-clean, look-ahead-free, and reusable. It is
**not** validated for production and is **not** merged to `main`.

---

## 1 · Motivation

Every strategy already on `main` is long-biased and/or trend/momentum/
risk-parity flavoured (cs_momentum, dual_momentum*, *_rp, trend_following,
regime, sma_crossover, grid, bb_reversion). A book of those sleeves is highly
correlated and directionally exposed. The obvious missing ingredient is a
**market-neutral relative-value** sleeve, which is exactly the textbook
cointegration pairs trade (Engle-Granger 1987; Gatev-Goetzmann-Rouwenhorst
2006). If it carried even a modest standalone edge it would be a strong
diversifier (acceptance criterion #2).

The trade hunts for two economically linked instruments whose **log-price
spread is stationary** (mean-reverting), and bets on convergence when the
spread stretches.

## 2 · Formula

For legs `A`, `B`, over a rolling window `W`:

```
beta_t  = Cov(logA, logB)_W / Var(logB)_W           # rolling OLS hedge ratio
alpha_t = mean(logA)_W - beta_t * mean(logB)_W
spread_t = logA_t - alpha_t - beta_t * logB_t        # residual
z_t = (spread_t - mean(spread)_W) / std(spread)_W
```

State machine (hysteresis): enter when `|z| >= entry_z`, exit when
`|z| <= exit_z`, bail when `|z| >= stop_z`. Beta-neutral sizing:
`w_A = ±g/(1+beta)`, `w_B = ∓g·beta/(1+beta)`, so portfolio return tracks the
spread return `r_A − beta·r_B` and gross exposure `|w_A|+|w_B| = g`.

All features are strictly backward-looking; the `PortfolioEngine` adds a
further `shift(1)` (decide at close `t`, fill at `t+1`). A truncation-
invariance unit test confirms no look-ahead.

## 3 · Data (traditional markets — the acceptance anchor)

Sandbox network is restricted to `raw.githubusercontent.com`. Within it:

| Market | Source | Coverage | Pairs tested |
|---|---|---|---|
| US equities | `plotly/datasets/all_stocks_5yr.csv` (S&P 500, daily OHLCV) | 2013-02 .. 2018-02 (1259 bars, 505 names) | KO/PEP, MA/V, HD/LOW, XOM/CVX, GS/MS, DUK/SO, WMT/TGT, CAT/DE |
| FX | `datasets/exchange-rates` (Fed H.10 daily USD rates) | 2018-01 .. 2026-05 (2091 bars, 10 majors) | AUD/NZD, NOK/SEK, EUR/CHF, EUR/DKK, EUR/SEK, AUD/CAD |

Crypto (coinmetrics) is used **only** as a robustness appendix (§7) and never
drives accept/reject, per the market-selection discipline.

Costs: equities 5 bps, FX 2 bps per trade. Pairs are gated by Engle-Granger
ADF on the **train window only** (t-stat < −2.0), so selection never peeks at
the OOS segment.

## 4 · Why it was rejected — the single cut lied, the walk-forward told the truth

A single 70/30 train/test cut looked like a clear accept. The rigorous
expanding-window walk-forward (re-select + re-tune per fold, concatenate the
OOS folds into one stream covering the whole sample) showed the single cut was
a favourable window, not an edge.

### US equity book (equal-weight across cointegrated pairs)

| Protocol | OOS Sharpe | Max DD | OOS span |
|---|---|---|---|
| Single 70/30 cut | **1.53** | −1.3% | 378 days (2016-08 .. 2018-02) |
| **Expanding walk-forward** | **0.33** | −3.4% | 1045 days (2013-12 .. 2018-01) |

Walk-forward regime decomposition (US equity book):

| Regime | OOS Sharpe | Return |
|---|---|---|
| 2013-2014 | 0.73 | +1.8% |
| 2015-2016 | 0.87 | +3.2% |
| 2017-2018 | **−1.37** | −2.4% |

The edge is positive but sub-threshold in 2013-2016 and **negative** in the
2017-2018 low-vol melt-up (spreads stopped reverting when everything drifted
up together). The honest aggregate OOS Sharpe is **0.33**, far below the
≥ 1.0 bar.

### FX book

| Protocol | OOS Sharpe | Max DD |
|---|---|---|
| Single 70/30 cut | −0.40 | −1.7% |
| Expanding walk-forward | **−0.47** | −3.9% |

FX walk-forward regimes (incl. the 2022 hiking bear that criterion #3
specifically rewards): 2019-2021 **−0.64**, 2022 **−0.68**, 2023-2025 −0.13.
Major FX relationships were not stationary enough net of cost in 2018-2025:
central-bank divergence, COVID, and the 2022 hikes broke historical co-moves.
The only strongly cointegrated FX pair, EUR/DKK (ADF t = −6.05), is a hard
ERM-II peg — its spread is too small to overcome even 2 bps of cost
(OOS Sharpe −0.97).

### Parameter stability (KO/PEP, full sample)

| entry_z | Sharpe |
|---|---|
| 1.0 | 0.74 |
| 1.5 | 1.00 (chosen) |
| 2.0 | 0.59 |

The 1.5 → 2.0 step drops Sharpe by 41%, exceeding the ≤ 30% stability bar.
Per-pair walk-forward medians were also unstable (e.g. GS/MS single-cut OOS
1.58 but WF median −0.28).

## 5 · Acceptance criteria — scored

| Criterion | Result | Pass? |
|---|---|---|
| #1 stock/FX OOS Sharpe ≥ 1.0, DD ≤ 30%, param-stable | WF Sharpe 0.33 (eq) / −0.47 (fx); param drop 41% | **No** |
| #2 correlation < 0.4 vs existing strategies | +0.10 / +0.14 / +0.12 (cs_momentum / risk_parity / universal_rp), all on 2013-2018 equities | Met numerically, **but worthless** — the stream it is uncorrelated to does not earn OOS |
| #3 strong in a regime (esp. 2022) with economic meaning | best WF regime 0.87 (eq 2015-16); 2022 FX −0.68 | **No** |

Criterion #2 is technically satisfied (low correlation), but a market-neutral
book that earns ~0 Sharpe OOS provides no real diversification value — being
uncorrelated to a non-earner adds nothing. Accepting on that basis would be
gaming the letter of the rule against its spirit.

## 6 · Root cause (this is an honest negative, not a bug)

The naive distance/cointegration pairs trade has well-documented alpha decay:
Do & Faff (2010) show pairs profitability fell sharply after ~2002 as the
trade crowded and execution costs ate the thin convergence spread. Finding a
sub-1.0, regime-fragile result on liquid US large-caps in 2013-2018 — and
nothing on 2018-2025 majors FX — is consistent with that literature, not a
sign the implementation is broken. The unit tests confirm the mechanics
(hedge-ratio recovery, entry/exit logic, sizing, causality) are correct.

## 7 · Crypto appendix (robustness only — excluded from the verdict)

| Pair | EG t | OOS Sharpe | Max DD |
|---|---|---|---|
| ETH/BTC | −2.20 | −1.07 | −37.7% |
| LTC/BTC | −2.18 | −0.60 | −40.8% |
| BCH/LTC | not cointegrated on train | — | — |

Even crypto pairs fail: the legs co-trend (shared "crypto beta") rather than
mean-revert around a stationary spread.

## 8 · When it would be worth retrying

1. **Higher-frequency data (intraday).** Pairs reversion is strongest at
   minutes-to-hours; daily bars miss most of it. Needs an intraday source
   (blocked in this sandbox).
2. **A broad, properly multiple-testing-controlled selection** across a large
   universe with a stationarity *and* economic-link filter, plus a
   half-life-aware holding cap — but beware: naive screening of all
   500·499/2 pairs is the classic overfitting trap and tends to make OOS
   *worse*, not better.
3. **Vol-targeting / Kelly-scaled book** so the stronger-conviction (lower
   half-life, higher ADF) pairs get more risk — may lift the book Sharpe, but
   only if the per-pair edge is real, which here it is not on daily bars.
4. **Cross-asset spreads with a genuine structural anchor** (e.g. an ETF vs
   its replicating basket, dual-listed shares, futures calendar spreads),
   where the cointegration is mechanical rather than statistical.

## 9 · Reproduce

```bash
uv run python research/pairs_trading_backtest.py   # full tables above
uv run pytest tests/test_pairs_trading.py -q        # 13 unit tests
```

Data loaders added to `research/data_loader.py`: `fetch_sp500_5yr()`,
`fetch_fx_daily()` (both cached under `research/data/`). These are the first
**traditional-market** sources wired into the research harness — they resolve
the equity-data blocker flagged in `research/meta/2026-05-07-bottlenecks.md`
(§2) and are reusable by future agents regardless of this rejection.
