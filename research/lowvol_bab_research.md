# Low-Volatility / Betting-Against-Beta (BAB) — Honest Validation

**Verdict: REJECT** on the committed US large-cap baseline (2008-01 → 2022-12).

Run it: `uv run python -m research.lowvol_bab_research`

## Mechanism (the hypothesis)

Leverage-constrained investors (pensions, mutual funds, many retail accounts) cannot lever a
low-beta portfolio up to their target return, so they reach for return by *over-paying for
high-beta names*. The result is a systematic mispricing: low-beta / low-volatility stocks earn
**higher risk-adjusted returns** than CAPM predicts, and high-beta stocks lower. Frazzini–Pedersen
(2014) "Betting Against Beta" and Black (1972) formalize it. The tradable form is market-neutral:
**long the lowest-trailing-vol stocks, short the highest.**

## Construction (strictly causal)

- Universe: 40 liquid US large-caps present under `market_data/us/stock/` (AAPL…XOM); market proxy `DIA`.
- Signal: trailing **63-day realized vol** ranked cross-sectionally each day. Long the lowest-vol
  tercile, short the highest, demeaned to **gross-1 long/short** (sum |w| = 1, net ≈ 0).
- Causality: vol is trailing; weights are `.shift(1)` before earning the day's return, so every
  weight on day *t* uses only data ≤ *t-1*. Days with < 6 named members are dropped.

## Results — the honesty battery

`from quant.experiment.stats import honesty_report` (`n_trials=10`, 252/yr) over **3,776 obs (15.0 yrs)**:

| Metric | Value |
|---|---|
| Naive Sharpe | **−0.312** |
| Lo Sharpe (serial-corr corrected) | **−0.416** |
| PSR = P(SR > 0) | **0.114** |
| MinTRL required vs observed | **∞ yrs** vs 15.0 |
| Harvey–Liu haircut (n_trials=10) | **100% removed → surviving Sharpe +0.000** |
| `significant` | **False** |

The strategy's Sharpe is not merely insignificant — it is **negative**. Long-low-vol /
short-high-vol *lost money* on this universe. MinTRL is ∞ (a non-positive Sharpe is never
significant at any record length), and the multiple-testing haircut removes 100% of an edge that
was already below zero.

## Factor-risk decomposition (last-date book, factor = DIA)

`fit_factor_risk_model` + `factor_risk_decomposition`:

- Net market-beta exposure of the book: **−0.245** (the short-high-vol leg carries more beta than
  the long-low-vol leg, so a gross-1 BAB book is *net short the market* — the classic BAB beta tilt
  that the original paper levers the long leg up to neutralize; we do not).
- Systematic (market) fraction of book variance: **52.7%**; idiosyncratic fraction: **47.3%**.

So the book is **about half a residual market bet**, not a clean idiosyncratic edge. Even the
risk that *is* idiosyncratic did not pay.

## Transaction-cost robustness

One-sided daily turnover **0.027** (low — vol ranks are sticky). Gross annual return **−3.31%**.

| Cost | Drag/yr | Net/yr | Net Sharpe | |
|---|---|---|---|---|
| 5 bps | 0.69% | −3.99% | −0.377 | DIES |
| 10 bps (2×) | 1.37% | −4.68% | −0.442 | DIES |

Costs are not the issue (turnover is tiny); the gross signal is simply negative, so it dies before
costs and stays dead after.

## Liquidity context

`amihud_illiquidity` (impact per $1M): median **2.1e-05**, max AMD **2.4e-04**, min AAPL **2.2e-06**.
The whole universe is deeply liquid mega-caps — the negative result is **not** a micro-cap /
illiquidity artifact. There is no hidden illiquidity premium being mis-measured here.

## Honest interpretation

Why does a well-documented anomaly reject here? **Sample, not method.** The classic BAB premium is
a *broad cross-section* effect — thousands of names with wide beta dispersion, where the low-beta
tail (utilities, staples) genuinely outperforms the high-beta tail (small speculative growth) per
unit of risk. This baseline is **40 hand-picked liquid large-caps**, almost all high-quality
survivors. Within that narrow, survivorship-tilted set:

- beta dispersion is compressed (everything is a large-cap), so the sort is weak;
- the "high-vol" leg here is names like **AMD / NVDA / ADBE**, which had enormous 2008–2022 runs —
  shorting them was a losing trade for most of the window;
- **survivorship bias cuts against the long-low-vol thesis**: every name survived, so the high-vol
  blow-ups that BAB is supposed to short out of the book never appear.

This is exactly the failure mode the framework's gates exist to catch: an anomaly that is real in
the literature is **not investable on the data actually in hand**, and the honest battery says so
(negative Sharpe, PSR 0.11, ∞ MinTRL, 100% haircut) rather than letting a marginal in-sample
number through.

**To revisit honestly** would require the survivorship-free `SP500Universe` PIT panel
(`sp500_close_panel`) — the full ~500-name cross-section with delisted names included — not this
25–40-name committed convenience baseline. On *this* committed data the verdict is **REJECT**.
