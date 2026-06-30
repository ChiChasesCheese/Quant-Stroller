# Overnight-drift basket on US equity ETFs — REJECT

_Routine: 2026-06-30. Clears `research/BACKLOG.md` C4 (overnight vs intraday decomposition)._
_Branch: `claude/stoic-carson-msklcf`. E2E: [`research/overnight_drift_e2e.py`](../overnight_drift_e2e.py). Report: [`research/overnight_drift_report.json`](../overnight_drift_report.json)._

## TL;DR

The well-known overnight premium **is real** on US equity ETFs in our 22-year
committed baseline — but with a realistic 4 bps round-trip per held night the
**basket net Sharpe is +0.01** and at 2× cost it collapses to **−1.00**.
This is the canonical *"true anomaly, dead after costs"* result the routine
warns about. The Strategy class and overnight/intraday return helpers are kept
in the codebase as clean primitives (they may compose into a future stronger
signal), but the strategy is not deployable as is.

## What was tried

**Strategy**: For each of `SPY / QQQ / IWM / DIA`, hold from close[t] to open[t+1]
whenever `close[t] > SMA200[t]`; otherwise stay flat overnight on that leg.
Equal-weight (1/N) across active legs.

**Backtest** (`research/overnight_drift_e2e.py`):
- Universe = 4 ETFs (basket, not a single-name cherry-pick).
- Window = 2004-01-02 → 2026-06-26 (5 656 bars), the committed
  `market_data/us/stock/` baseline — covers GFC, COVID, 2022 hike-bear and
  the 2023-25 recovery.
- Cost = 4 bps round-trip per held overnight per ETF (one trip = enter at
  close, exit at next-day open). Stress at 8 bps.
- OOS = 70/30 chronological split **and** 5-fold expanding window. All five
  folds reported with worst-fold flagged (no mean-hiding).
- Truncation / DSR / data-quality through `run_experiment` on a
  synthetic-close bundle whose `pct_change` equals the per-asset overnight
  return.
- Correlation against an equal-weight long-only basket of the same 4 ETFs
  (the "long equity book" baseline).

## The underlying anomaly is real

Per-asset full-sample overnight vs intraday decomposition (gross, no cost):

| ETF | overnight total return | intraday total return | overnight Sharpe | intraday Sharpe |
|-----|---:|---:|---:|---:|
| SPY | +276 % | +74 % | +0.58 | +0.24 |
| QQQ | +924 % | +88 % | +0.90 | +0.25 |
| IWM | +901 % | −46 % | +0.83 | −0.04 |
| DIA | +184 % | +74 % | +0.49 | +0.25 |

Overnight dominates the total premium on every leg, and on IWM the intraday
leg is even mildly negative — Lou-Polk-Skouras / Cliff-Cooper-Gulen
literature reproduced cleanly on the committed baseline. The gated harness
on the basket strategy (cost-free, signal only) returns
**Sharpe = 0.80, MaxDD = −26 %, all gates `ok` (truncation / DSR / data
quality)**. So neither lookahead nor data artefacts explain the result —
the gross anomaly is genuine.

## Why it fails after cost

Round-trip cost = enter at close[t], exit at open[t+1] = 1 trip per held
night per leg. At 4 bps × 4 active legs × 0.25 weight = 4 bps per *full*
active day; annualised that is ~10 %/yr drag against a ~6-8 %/yr gross
basket CAGR. There is no slack.

Headline (4 bps round-trip, trend filter on, 200-DMA):

| view | Sharpe | CAGR | MaxDD |
|------|---:|---:|---:|
| full sample (5 656 bars) | **+0.01** | −0.3 % | −36 % |
| 70/30 OOS (2019-09 → 2026-06) | +0.27 | +2.2 % | −21 % |
| 2× cost (8 bps) | **−1.00** | −8.3 % | −87 % |

5-fold expanding-window OOS:

| fold | window | Sharpe | MaxDD |
|---|---|---:|---:|
| 1 | 2004-01 → 2008-06 | −0.06 | −11 % |
| 2 | 2008-07 → 2012-12 | −0.11 | −18 % |
| 3 | 2012-12 → 2017-06 | **−0.49 (worst)** | −23 % |
| 4 | 2017-06 → 2021-12 | +0.56 | −20 % |
| 5 | 2021-12 → 2026-06 | −0.08 | −20 % |

Mean fold Sharpe **−0.03**, worst fold **−0.49** — no time period rescues
this configuration. Fold 4 (2017-2021, the post-Trump-tax-cut bull) is the
only positive window.

Regime decomposition (full sample, net of 4 bps):

| regime | total return | Sharpe | MaxDD |
|---|---:|---:|---:|
| GFC 2008 | +6 % | +0.45 | −10 % |
| COVID 2020 | −10 % | −1.72 | −20 % |
| Hike-bear 2022 | −12 % | −2.22 | −12 % |

The pitch "overnight drift survives bear regimes because the trend filter
goes flat" is **falsified**: COVID and 2022 are both deeply negative
contributors. The filter goes flat too late on V-shaped drawdowns (COVID)
and whipsaws in the choppy 2022 environment. 2008 squeaks positive but is
tiny vs the equity-book buy-hold's own +6 %.

Parameter stability (varying trend window):

| config | Sharpe | CAGR | MaxDD |
|---|---:|---:|---:|
| filter on, t = 200 (headline) | +0.01 | −0.0 % | −36 % |
| filter on, t = 100 | −0.18 | −2 % | −51 % |
| filter on, t = 250 | −0.03 | −1 % | −40 % |
| filter off, unconditional | −0.14 | −2 % | −57 % |

All neighbouring configurations are negative-to-near-zero. The 1 757 % "max
neighbour deviation" reported by the script is a numerical artefact of
dividing by a headline near 0 — the *absolute* spread is 0.19 Sharpe,
within noise. The whole family is flat-to-negative net of cost; tweaking
the trend window does not unlock alpha.

## Diversifier criterion also fails

OOS correlation with the equal-weight long-only basket is **ρ = +0.47** on
the 70/30 test window (and +0.42 full-sample), above the 0.40 ceiling that
criterion (I-2) would require. Even if the standalone Sharpe were healthier,
this configuration is too long-biased on the days it holds (every leg
moving with the broader market) to count as a real diversifier.

## Verdict against the acceptance protocol

| criterion | result |
|---|---|
| (I-1) standalone basket OOS Sharpe ≥ 1.0, worst fold ≥ 0, MaxDD ≤ 30 % | **FAIL** (Sharpe 0.01, worst fold −0.49, MaxDD −36 %) |
| (I-2) diversifier — Sharpe ≥ 0.5 net AND \|ρ\| < 0.4 | **FAIL** (Sharpe 0.01, ρ +0.47) |
| (II-a) 2× cost still survives | **FAIL** (−1.00) |
| (II-b) worst fold not catastrophic | **FAIL** (−0.49) |

`PASS` requires (I-any) AND (II-all). All four are FAIL → **REJECT**.

## What would be needed to revisit

The gross anomaly is strong (harness Sharpe 0.80, all gates clean), so the
strategy is **not** dismissable as data-mined. To bring it across the line
one of the following would have to change:

1. **Materially lower per-trade cost.** At ≤ 1 bp round-trip (HFT-grade
   execution, not retail) the gross drag drops below the gross premium
   and net Sharpe is plausibly 0.4-0.5. Repo currently models retail-side
   costs; an institutional execution path would belong in the broker layer
   first, then this rule becomes worth re-testing.
2. **Conditional gating that earns its name.** A per-asset signal that
   only holds overnight when conditional expected gap >> 4 bps (e.g. after
   weak intraday days; after specific event windows; gated on credit
   spreads or VIX term-structure regime) would cut trades and improve
   per-trade alpha. Naive trend-filter does neither, and the BACKLOG
   already lists 2 rejected vol-managed variants — any new gating must
   beat that bar.
3. **Cross-sectional formulation.** Hold the relative-overnight winners
   long and losers short; market-neutral form is dollar-neutral on the
   long-biased ETF basket and would mechanically cut the +0.47
   correlation. Requires a long-short engine. Distinct enough from the
   #9/#25/#51/#56 rejected single-stock reversal family that it could
   be its own future BACKLOG item.

## What is kept

- `src/quant/strategy/overnight_drift.py` — the `OvernightDrift` class
  (Strategy ABC) plus `overnight_returns()` / `intraday_returns()` pure
  helpers. They are small, well-tested (12 unit tests including a
  truncation-invariance reflection) and reusable building blocks for any
  follow-up that tries one of the directions above. Removing them would
  delete the only place in the repo that models close→open vs open→close
  decomposition.
- `tests/test_overnight_drift.py` — 12 tests including the no-lookahead
  audit (signal[:k] is byte-identical under truncation) and the
  decomposition algebra identity `(1+overnight)*(1+intraday)-1 == close
  pct_change`.
- `research/overnight_drift_e2e.py` + `research/overnight_drift_report.json`
  — the full reproducible record so a future agent does not redo the
  same fail.

The strategy is **not** wired into the dashboard or default CLI list — it
exists as a primitive, not as a deployable book entry.
