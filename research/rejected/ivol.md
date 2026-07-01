# REJECTED — Idiosyncratic-volatility (Ang-Hodrick-Xing-Zhang 2006) LONG-ONLY on US mega-caps

**Date:** 2026-07-01   **Script:** `research/ivol_e2e.py`
**Verdict:** REJECT. The AHXZ low-idio-vol anomaly is NOT distinguishable from beta on a
survivorship-biased US mega-cap universe over the 2015-2026 OOS window — it underperforms
even the equal-weight benchmark that shares the same survivorship bias.

## What we tried

Ang, Hodrick, Xing, Zhang (2006, JoF, "The Cross-Section of Volatility and Expected Returns"):
sort stocks by CAPM-residual (idiosyncratic) volatility and long the bottom quintile. The claim
is that low-idio-vol stocks earn positive risk-adjusted returns and that this is distinct from:
- **total-vol** low-vol anomaly (`low_vol_long`) — conflates beta with idio, a low-beta noisy
  name and a high-beta clean name can rank the same way
- **betting-against-beta** — sorts on systematic exposure, not residual variance

We added `idio_vol(close, market, lookback)` and `low_ivol_long(close, market, lookback, frac)`
to `quant.alpha.cross_section`, with the standard vectorized identity
`Var(residual) = Var(r_i) * (1 - corr(r_i, r_m)²)`. Tests verify the discriminating case
(a high-beta all-systematic name has LOWER idio vol than a low-beta noisy name — the ordering
where idio-vol must diverge from total-vol) and that the factor is lookahead-truncation-invariant.

Universe: the 74 individual stocks in the committed baseline (89 minus SPY/QQQ/IWM/DIA/9
sector ETFs/TLT/GLD — those are the market, not names to rank). Pre-registered params from
AHXZ: `lookback=60`, `frac=0.2`. Fees 5bps + 2× at 10bps. Ran through `run_experiment`
(purged/embargoed 5-fold OOS, DSR gate with `n_trials=2` for ivol+lvol tested).

## Result — indistinguishable from beta, MaxDD > cap, no diversification

Headline table (5-fold OOS, purged/embargoed, 2015-03-27 → 2026-06-25 concat OOS):

| signal | fee | OOS Sharpe | worst-fold | MaxDD | CAGR | DSR P | verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| **low_ivol (pre-reg)** | 5bps | **0.57** | 0.31 | **−37.6%** | 8.6% | 0.92 | REJECT |
| low_ivol | 10bps | 0.55 | 0.28 | −37.6% | 8.2% | 0.91 | REJECT |
| low_vol (baseline) | 5bps | 0.50 | 0.13 | −32.9% | 6.3% | 0.87 | REJECT |
| low_vol (baseline) | 10bps | 0.47 | 0.11 | −32.9% | 6.0% | 0.86 | REJECT |

Benchmarks over the same window:

| benchmark | Sharpe | MaxDD | CAGR |
|---|---:|---:|---:|
| SPY buy&hold | **0.73** | −34.1% | 12.0% |
| Equal-weight 74 stocks | **0.82** | −33.6% | 13.5% |

**Both benchmarks beat the strategy.** EW-74 shares the exact same survivorship bias as
low_ivol (drawing from the same 74-name universe) and still delivers +0.25 higher Sharpe,
so the underperformance is NOT explained by survivorship-adjustment.

Correlations (monthly OOS returns):

| | ivol | lvol | SPY | EW74 |
|---|---:|---:|---:|---:|
| ivol | 1.00 | 0.90 | **0.86** | **0.89** |
| lvol | 0.90 | 1.00 | 0.68 | 0.76 |
| SPY  | 0.86 | 0.68 | 1.00 | 0.96 |
| EW74 | 0.89 | 0.76 | 0.96 | 1.00 |

Parameter stability sweep (5bps OOS Sharpe — DIAGNOSTIC, not headline; the headline is
pre-registered at 60/0.2):

| lookback \ frac | 0.10 | 0.20 | 0.30 |
|---:|---:|---:|---:|
| 30 | 0.41 | 0.40 | 0.50 |
| 60 | 0.48 | **0.57** | 0.67 |
| 120 | 0.59 | 0.69 | 0.65 |

Best cell (120, 0.20) = 0.69, still far below the 1.0 acceptance line. The surface is
monotonic in `lookback`, which fits the noise-averaging story but doesn't reveal an edge.

Regime split (monthly, annualized Sharpe at 12/yr):

| window | ivol Sharpe | ivol total | SPY Sharpe | SPY total |
|---|---:|---:|---:|---:|
| GFC (2007-10) | (no OOS data — pre-CV split) | | | |
| COVID (2020-21) | 0.57 | +20.7% | 1.09 | +47.6% |
| Bear (2022) | −0.31 | −8.0% | −0.81 | −19.5% |
| Recovery (2023-25) | 1.02 | +41.5% | 1.68 | +78.3% |

The "GFC no data" row exists because the 5-fold expanding-window CV puts the first test
fold in the middle of the sample (post-2015 with a 2004 start) — one of the strategy's
main claims (defensive in a real crash) simply cannot be validated on this OOS window.

## Verdict against acceptance criteria

**Criterion (I) — one core must be true:**
- **(I.1) Independent alpha (basket OOS Sharpe ≥ 1.0, worst fold ≥ 0, MaxDD ≤ 30%, stable):**
  0.57 < 1.0 (worst fold 0.31 is at least ≥ 0), **MaxDD −37.6% > 30% cap**. FAIL.
- **(I.2) Real diversifier (basket Sharpe ≥ 0.5 net cost AND corr < 0.4 with the book):**
  0.57 clears the Sharpe bar barely, but corr with SPY = 0.86 and with EW74 = 0.89
  and with lvol = 0.90 — nowhere near the 0.4 threshold. FAIL.

**Criterion (II) guards:**
- Not headlined on a single stock: OK, this is basket-level.
- 2× cost survival (0.57 → 0.55): OK.
- 2022 bear performance: −8% (better than SPY −19.5%), but the strategy did NOT claim to be
  crisis-defensive so the guard doesn't apply here.
- No blacklist tickers used: OK.
- Worst fold not catastrophic: worst fold 0.31 is positive.
- **Underperforms same-universe EW benchmark** — automatically fails the "not just beta" spirit.

## Why the anomaly did not show up

Three plausible reasons, in decreasing order of confidence:

1. **The 89-symbol universe is post-2004 mega-cap survivors** — the AHXZ anomaly is
   documented on the full NYSE cross-section including small-caps. On today's mega-caps
   the "low idio vol" quintile is dominated by defensives (PG, KO, JNJ, PEP, WMT) that
   are ALSO low-beta — so the strategy collapses to a low-beta defensive tilt without
   the residual-variance edge. This is the same universe pathology that killed the
   2026-06-26 BAB attempt on a similar narrow universe.

2. **The OOS window (2015-2026) is a tech-mega-cap-dominant regime** where any low-vol
   defensive strategy structurally underweights the AAPL/MSFT/NVDA/META names that drive
   index returns. The regime table's "Recovery (2023-25) ivol 1.02 vs SPY 1.68" is the
   same story — the strategy IS positive, just structurally behind.

3. **60d is too short to strip beta cleanly** — the parameter sweep does trend better with
   120d (0.69), consistent with the noise-in-beta-estimation story, but 0.69 still misses
   the acceptance line by a lot.

## When it would be worth revisiting

- **On the PIT S&P 500 universe** once `sp500_close_panel` is wired into a fetch pipeline
  (BACKLOG "**PIT universe next step**" for BAB/residual-momentum/52wh mentions the same
  fix). AHXZ's canonical result needs a wider cross-section than 74 large-caps.
- **As a residual-momentum ingredient** (BACKLOG C-family). Idio vol can be a legitimate
  denominator when normalizing raw momentum into a Sharpe-momentum-of-residuals score —
  but that's a different factor, not this one.
- **On A-share small/mid-cap where the anomaly is documented stronger** (the smaller,
  noisier universe is precisely where AHXZ's cross-sectional dispersion is largest).
  A-share long-only is deployable (no short leg needed).

Do NOT re-test this exact construction on this exact 74-name universe. It's a beta trade
dressed up as a factor, and the numbers are the numbers.
