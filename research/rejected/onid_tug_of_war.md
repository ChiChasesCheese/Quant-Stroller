# REJECTED — Overnight-Intraday Tug-of-War L/S on US large-cap baseline

**Date:** 2026-07-08   **Script:** `research/onid_tug_of_war_e2e.py`   **Branch:** `agent/research-2026-07-08-onid-tow`
**Verdict:** REJECT. Fails criterion (I) on every dimension AND criterion (II) on regime
(2020-2021 −0.94, 2022 −0.73). The Lou-Polk-Skouras (2019) tug-of-war anomaly IS present in
session-decomposed forward returns on this universe but the two components CANCEL in the
total (close-to-close) forward return, so a monthly L/S factor trading close-to-close loses
money out-of-sample.

## What we tried

**Signal:** ``z(trailing_overnight_return) − z(trailing_intraday_return)`` at a 63-day lookback,
cross-sectionally per date. Rationale — Lou-Polk-Skouras (RFS 2019, "A Tug of War: Overnight vs
Intraday Expected Returns") document that overnight (close→open) and intraday (open→close)
returns have *opposite* persistence signs driven by distinct investor clientele. A stock with
high recent overnight AND low recent intraday should be long-preferred on both counts, so the
difference of the two z-scores is the LPS composite signal.

**Strategy:** dollar-neutral cross-sectional L/S. Top/bottom quintile equal-weight, monthly
rebalance, held close-to-close. Runs on the 90-symbol US committed baseline (2004→2026, real
listing dates) through the mandatory `run_experiment` chokepoint (`family=on_id_tug_of_war`,
`stack=alpha`, `market=us.stock`).

## Result — negative everywhere

| view | Sharpe | MaxDD | notes |
|---|---|---|---|
| `run_experiment` 5-fold OOS @ 5 bps | **−0.17** | −52.8% | DSR gate FAIL (P=0.05 vs 0.95) |
| 5-fold @ 5 bps, per-fold | +0.28, +0.25, **−0.82**, **−0.58**, +0.29 | | worst fold ≪ 0 → strict criterion (I.1) FAIL |
| 5-fold @ 10 bps (2× cost) | −0.25 | −54.1% | signal negative even before cost → not a cost problem |
| 5-fold @ 0 bps | **−0.09** | | gross alpha is negative to begin with |
| 70/30 walk-forward test @ 5 bps | −0.38 | −52.8% | test-set separately negative |

**Regime split @ 5 bps** — the strategy underperforms in the regimes it needed to prove itself in:

| regime | Sharpe | total | n |
|---|---|---|---|
| 2015-2020 | +0.29 | +11.2% | 1197 |
| **2020-2021** | **−0.94** | **−27.7%** | 505 |
| **2022** | **−0.73** | **−12.9%** | 251 |
| 2023-2026 | +0.11 | +1.8% | 877 |

**Parameter stability (lookback grid, frac=0.2, 5 bps):**

| lookback | 21 | 42 | 63 | 84 | 126 |
|---|---|---|---|---|---|
| Sharpe | −0.41 | −0.50 | −0.17 | −0.12 | −0.40 |

All negative, best-vs-neighbours deviation ≥ 30% (best 84 vs neighbour 126: (−0.12 − −0.40)/−0.12 = 233%).
The "signal" is unstable across neighbouring lookbacks — not a robust edge.

**Correlations:** corr(strategy, SPY) = +0.11, corr(strategy, EW90) = +0.08. Low, but standalone
Sharpe is *negative*, so criterion (I.2)'s "corr < 0.4 AND Sharpe ≥ 0.5 net" is out of reach.

## Why — the empirical mechanism check exposes the problem

Before running the harness, `scratchpad/probe_oi2.py` measured trailing-overnight signal IC
against three separate forward targets:

| trailing overnight lookback | forward horizon | IC vs fwd_overnight | IC vs fwd_intraday | IC vs fwd_total |
|---|---|---|---|---|
| L=63d | h=21d | **+0.14** | **−0.09** | **−0.005** |
| L=252d | h=21d | **+0.18** | −0.09 | +0.017 |

The LPS pattern **is real** on this universe in session-decomposed forward returns — overnight
persists and intraday reverses. But the total-return IC is essentially zero because the two
effects cancel. The composite score `z(on) − z(id)` therefore has near-zero total-return IC
and its sign flips randomly across sub-samples, producing the wildly divergent per-fold Sharpes
above.

The other empirical fact: the 15-ETF equal-weight "hold overnight only" basket earned a
Sharpe **+0.81** gross (annual +8.1%) full-sample. So the overnight *premium* is real and large
here. But **capturing it requires trading at open and close every day** — 2 round trips per day
at even 2 bps/side each turns the +0.81 gross into a Sharpe **−0.92** (probe row `cost 2.0bps/side`).
The tradeable form dies to cost.

## Contribution and next steps

1. **Adds a decisive REJECT for the OI tug-of-war family on close-to-close US large-cap L/S.**
   This complements the earlier finding from the 43-family generator scan (`overnight` topped CN
   rank IC at 0.56 but failed DSR at 0.14; US worse). The specific *combined* composite has now
   been tested and joins the REJECTED list.
2. **Adds `quant.alpha.overnight_intraday` — reusable pure-python session decomposition + score
   builder + L/S weight generator, TDD-verified against the truncation-invariance gate.** These
   are useful primitives even if the composite doesn't clear the strict bar — a future test that
   uses only the overnight persistence signal (long-only, higher breadth, fundamentals-tilted) or
   a small-cap universe (where LPS finds the effect strongest) can build on them.
3. **When would we revisit?** The mechanism cancellation is universe-specific. If the 90-symbol
   large-cap baseline is replaced by a wider survivorship-free universe including small caps
   (SP500 PIT with EODHD adjusted feed), the composite may finally produce net-of-cost total-return
   alpha. That IS in the BACKLOG data-gated queue. Until then this family is done.

## Files

- `src/quant/alpha/overnight_intraday.py` — session return primitives + tug-of-war score
- `src/quant/alpha/overnight_intraday_ls.py` — dollar-neutral monthly rebalanced L/S weights
- `tests/test_overnight_intraday.py` — 10 TDD behaviours (schema, arithmetic, causal, ledger-neutral)
- `research/onid_tug_of_war_e2e.py` — full evaluation (harness + 5-fold + regime + cost sweep + corr)
- `research/rejected/onid_tug_of_war.md` — this note
