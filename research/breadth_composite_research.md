# Breadth thesis on the committed US baseline: does combining weak signals beat the best one?

**Question.** The Grinold-Kahn fundamental law `IR = IC · √Breadth` — the math case behind the
WorldQuant / Citadel habit of combining many weak, low-correlation signals — predicts that four
IC≈0.01 signals, if independent, should out-earn the best single one. Does that hold empirically on
the committed `market_data/` US-equity baseline, using the framework's own
`alpha.breadth` + `alpha.orthogonalize` tooling?

**Honest verdict: NO — combining did not beat the best single signal on this slice.** And the *why*
is the whole point: breadth only pays when each marginal signal carries positive expectancy. Three
of the four signals here had near-zero or negative standalone edge, so averaging them in *diluted*
the one decent signal rather than diversifying it.

## Setup (strictly causal)

- Data: `CsvBarStore` committed daily closes, 27 liquid large-caps, 2008-01-02 → 2022-12-30 (3,777
  days). No network.
- Four cross-sectional, z-scored, `.shift(1)` signals: **12-1 momentum**, **low-vol** (−63d vol),
  **short reversal** (−5d return), **52w-high proximity** (close / 252d-high).
- Standalone IC via `alpha.breadth.information_coefficient(signal.shift(1), forward_returns)`;
  standalone Sharpe from a dollar-neutral L/S book (weights = demeaned z-score, formed at t-1).
- Combine two ways: **(a) raw average** of the 4 z-scores; **(b) orthogonalized** — per name,
  Löwdin-whiten the 4 signal time series with `symmetric_orthogonalize`, then z-score + average.
- `fundamental_law(mean_ic, breadth=4)` predicted IR vs realized; `honesty_report(n_trials=10)`.

## Results

| Signal | IC | Standalone L/S Sharpe |
|---|---:|---:|
| momentum_12_1 | **+0.0137** | **+0.19** |
| low_vol_63d | −0.0040 | −0.45 |
| reversal_5d | +0.0034 | +0.09 |
| high_prox_252 | +0.0018 | −0.43 |
| **mean** | **+0.0037** | — |

Mean pairwise correlation of the standalone books: **+0.16** (range −0.20 .. +0.69) — momentum and
52w-high are the +0.69 pair (both trend-following), so the four are *not* the independent bets the
breadth law assumes.

| Book | Sharpe | Beats best single (+0.19)? |
|---|---:|:---:|
| raw-average composite | **−0.34** | No |
| orthogonalized composite | **−0.40** | No |
| best single (momentum) | +0.19 | — |

**Fundamental law check.** mean per-signal IC +0.0037 → predicted per-bet IR `IC·√4` = +0.0074.
Composite forecast IC: raw +0.0058, orth +0.0022 — both **below** the best single signal's IC
(+0.0137). The composite did not even improve forecasting skill, let alone Sharpe.

**Honesty report** on the best composite (n_trials=10): naive Sharpe −0.34, Lo Sharpe −0.30,
PSR 0.094, surviving Sharpe 0.00, **significant = False**. (The best *single* signal's +0.19 Sharpe
over 15y is itself far too weak to clear the bar either — this universe of 27 names gives almost no
cross-sectional breadth.)

## Interpretation — why the thesis failed here (and where it would hold)

1. **Garbage-in: three of four signals had no edge.** `IR = IC·√Breadth` assumes each signal has
   *positive* IC. Low-vol (−0.45 Sharpe) and 52w-high (−0.43) were outright negative on this slice;
   reversal (+0.09) was a coin flip. Averaging four signals when three are noise/negative pulls the
   composite toward the losers — exactly what happened (best single +0.19 → composite −0.34). The
   law diversifies *skill*, it cannot manufacture it.
2. **Breadth was tiny.** √Breadth needs *independent* bets. With only 27 names and a +0.16 mean
   cross-signal correlation (momentum/52w-high at +0.69), the effective breadth is a small fraction
   of the nominal 4 — not enough √-leverage to matter even if every signal were good.
3. **Orthogonalization didn't rescue it** (−0.40 vs −0.34 raw). Decorrelating signals only helps
   when you're double-counting *good* signals; whitening a pool that's mostly noise just
   re-weights the noise. It correctly stopped the momentum/52w-high pair from double-counting, but
   there was no positive composite to protect.

This is a *faithful negative result*, not a tooling failure: the breadth machinery worked exactly as
specified and honestly reported that this particular 4-signal pool on 27 names does not clear the
bar. The thesis would be expected to hold with (a) a wider universe (hundreds of names → real
breadth) and (b) signals each pre-screened to have positive standalone IC before combining.

## Reproduce

```bash
uv run python -m research.breadth_composite_research
uv run ruff check research/breadth_composite_research.py   # passes
```
