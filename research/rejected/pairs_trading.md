# REJECTED — Cointegration pairs trading (statistical arbitrage)

**Date:** 2026-05-23
**Status:** Rejected as a live strategy. Implementation + tests retained
(`src/quant/strategy/pairs_trading.py`, `tests/test_pairs_trading.py`) as a
correct, audited foundation for the documented retry path below.
**Verdict driver:** no edge on the **traditional-market anchor** (US equity
pairs 2013-2018, major FX pairs 2010-2026) — and, decisively, **no edge even
gross of transaction costs**. This is an alpha problem, not an implementation
or a cost-model problem.

---

## 1 · Motivation and what was built

Two assets driven by the same factor (two beverage majors, two payment
networks, two banks, two commodity currencies) trade as noisy multiples of
each other; the log-price *spread* is stationary and mean-reverting. Trade
the band: short the rich leg / long the cheap leg when the spread stretches,
unwind on convergence. The canonical relative-value play (Gatev-Goetzmann-
Rouwenhorst 2006; Engle-Granger 1987; Vidyamurthy 2004).

The appeal for *this* repo was diversification: every one of the 12 shipped
strategies is directionally long (procyclical). A dollar-/beta-neutral pairs
book has ~zero net market exposure, so its return stream is mechanically
near-uncorrelated with the existing book — exactly acceptance criterion #2.

`PairsTrading(PortfolioStrategy)` implements, per pair, all strictly causal:

- **Hedge ratio** `beta_t = Cov_w(a,b)/Var_w(b)` (rolling OLS slope of log a
  on log b), `shift(1)`.
- **Spread** `s_t = a_t − beta_t·b_t`.
- **Z-score** `z_t = (s_t − mean_w(s)_{t-1}) / std_w(s)_{t-1}`.
- **State machine** on the spread: open at `|z|>entry_z`, close at
  `|z|<exit_z`, hard-stop (suspected cointegration break) at `|z|>stop_z`,
  flat when the rolling beta turns non-positive.
- **Weights**: beta-neutral legs (`+1` unit A vs `−beta` units B), per-pair
  gross normalized to `gross/n_pairs`, emitted as signed weights into the
  full panel. The `PortfolioEngine` executes the negative legs as shorts
  (verified directly).

13 unit tests cover the hedge-ratio/z-score math, the state machine,
beta-neutrality, gross bounding, NaN/short-input handling, and
look-ahead/truncation invariance. All pass; the rejection is **not** a bug.

## 2 · Data (supersedes the 2026-05-07 "no equity data" bottleneck)

The 2026-05-07 meta note concluded no US equity OHLC was reachable inside the
`raw.githubusercontent.com`-only sandbox. **That is no longer true** — two
real traditional-market sources were found and wired into
`research/data_loader.py`:

- `plotly/datasets/all_stocks_5yr.csv` — **S&P 500 daily OHLCV, 2013-02 →
  2018-02**, 505 tickers × 1259 bars. Real US equity prices.
- `datasets/exchange-rates/daily.csv` — **Fed H.10 daily noon FX rates vs
  USD, 1971 → 2026-05**, 22 currencies. Real traditional FX, covers 2022.

This unblocks honest traditional-market validation for all future rounds. No
crypto was used here — a market-neutral book has no rocketship to launder, so
the anchor stays traditional throughout.

## 3 · Results — traditional markets (the anchor)

Pairs fixed **ex-ante on economic grounds**, never scanned for cointegration
on the sample.

### 3a · US equity pairs (KO/PEP, V/MA, JPM/BAC, XOM/CVX, HD/LOW), 5 bps/side

| metric | value |
|---|---|
| full-sample Sharpe (60/60, entry 2.0) | **−0.27** |
| **gross-of-cost** Sharpe | **−0.07** |
| walk-forward 70/30 OOS Sharpe | **−0.37** |
| 5-fold expanding OOS | 2/5 positive, mean −0.05, median −0.58 |
| MaxDD | −6.3% |
| param grid (entry × z-window) Sharpe | **−0.27 … +0.04** (sign-flipping) |
| corr vs CSMomentum / RiskParity / EW buy-hold | −0.23 / −0.33 / −0.32 |

The correlation *is* < 0.4 (|avg| ≈ 0.29) — but with ~0 return that is
diversification of *nothing*. You do not allocate to a zero-Sharpe stream
because it is uncorrelated.

### 3b · FX pairs (AUD/NZD, AUD/CAD, NOK/SEK, EUR/CHF), 2 bps/side, 2010-2026

| metric | value |
|---|---|
| full-sample Sharpe | **−0.01** |
| gross-of-cost Sharpe | **+0.12** |
| walk-forward 70/30 OOS Sharpe | **+0.04** |
| regime Sharpe 2019 / 2020 / 2021 / **2022** / 2023-25 | +0.81 / +0.31 / +0.92 / **+0.07** / +0.12 |

The 2022 hiking-bear regime — the one a market-neutral book is *supposed* to
shine in — delivers Sharpe ≈ 0. No regime carries the strategy.

### 3c · Broad diversified book (34 ex-ante sector pairs), equities, 5 bps/side

Built to test whether a single narrow pair-set was just unlucky and whether
diversifying away idiosyncratic spread risk reveals an edge. It does not:

| config (beta/z, entry, exit) | gross Sharpe | net Sharpe | OOS net Sharpe |
|---|---|---|---|
| 60/60, 2.0, 0.5 | −0.16 | −0.52 | −1.12 |
| 120/120, 2.0, 0.0 | −0.31 | −0.39 | −0.37 |
| 90/90, 2.0, 0.5 | −0.78 | −1.01 | −0.97 |
| 60/30, 2.0, 0.5 | +0.22 | −0.30 | −2.20 |
| 120/60, 2.5, 0.0 | −0.06 | −0.15 | −0.45 |
| 252/120, 2.0, 0.0 | −0.13 | −0.18 | +0.71 |

Gross-of-cost Sharpe spans −0.78…+0.22; net OOS is negative in 5 of 6
configs. The lone +0.71 OOS (252/120) is one cell in a sea of negatives —
selecting it would be precisely the overfit-by-search the brief forbids.

## 4 · Why it failed

1. **No raw edge.** Gross-of-cost Sharpe sits at/below zero across pairs,
   windows, and both asset classes. Costs are not the culprit; there is no
   convergence premium left to harvest on liquid large-caps or G10 FX at
   daily frequency.
2. **Consistent with the literature.** Do & Faff (2010), *"Does Simple Pairs
   Trading Still Work?"* document the decay of distance/cointegration pairs
   profitability to near zero by the late 2000s, concentrated in exactly the
   liquid, heavily-arbitraged large-caps used here. GGR's headline returns
   came from a 1962-2002 window and from a far broader, less-efficient
   cross-section.
3. **Parameter instability.** Sharpe flips sign across adjacent parameters —
   the signature of noise-trading, not a stable signal whose knob is merely
   miscalibrated.
4. **No saving regime.** Including 2022 (via FX) — the drawdown a neutral
   book should exploit — yields Sharpe ≈ 0.

Acceptance criteria: #1 fails (OOS Sharpe < 1.0, not even positive); #3 fails
(no strong regime + the economic premium is empirically absent); #2 is
numerically met on correlation but is void because the strategy has no return
to diversify with. **Reject.**

## 5 · Conditions under which a retry is warranted

Keep `pairs_trading.py` — the machinery is correct. Re-attempt only with a
*different edge source*, not different knobs on this one:

- **Intraday data.** The convergence premium that survives is at the
  minutes-to-hours horizon (open-gap reversal, lead-lag). Daily bars sample
  too coarsely. Needs an intraday feed — outside the current sandbox.
- **Cointegration-*screened* universe with proper OOS hygiene.** Run an
  Engle-Granger / Johansen test on a *training* window, trade only pairs that
  pass, re-screen on a rolling basis. This adds genuine selection (still
  causal) rather than the fixed economic pairs used here. Worth trying on the
  full S&P 505 cross-section (500+ names → thousands of candidate pairs).
- **Less-efficient cross-sections.** Small-caps, ADR-vs-local, or
  ETF-vs-basket where the arbitrage is capacity-constrained. Daily may suffice
  there; the current dataset (S&P large-caps) is the worst case.
- **Higher-vol regime / event-driven.** Pairs P&L is realized in vol spikes;
  a longer sample dominated by stress (not the 2013-2018 low-vol melt-up)
  could change the picture. The FX 2010-2026 window already includes stress
  and still failed, so this is the weakest of the four.

Until one of those is available, classic daily pairs trading on liquid names
is a documented dead end and should not be re-tried as-is.
