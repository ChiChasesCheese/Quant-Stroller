# Bond Term-Premium Carry — REJECT

**Branch:** `claude/stoic-carson-xw63uy` · **Date:** 2026-07-02

## One-line verdict

Basket (TLT+LQD+HYG) 5-fold OOS Sharpe **-0.07** (worst fold **-0.28**) at 5 bps
cost — no independent alpha and no positive analyst even before verifying with 2×
cost or stability. Fails criteria (I).1 and (I).2 outright. Kept in the codebase
as `quant.alpha.bond_carry.TermSlopeCarry` + `quant.strategy.bond_carry.BondCarryTiming`
(with tests + type-checks green) so the machinery is reusable for a follow-up
that combines the carry gate with a stronger driver.

## What was tested

- **Signal:** trailing 3-year z-score of the `UST10Y - UST3M` slope
  (committed under `market_data/macro/`, no network hop), gated by a
  per-asset 3-month momentum filter (`close.pct_change(63) > 0`).
- **Rule:** long-only, 1/N basket weight when both gates agree; 0 otherwise.
- **Universe:** TLT (long Treasury), LQD (investment-grade credit),
  HYG (high yield) — three US bond ETFs, headline is the basket.
- **Window:** 2007-04 → 2026-06 (HYG inception + 1), 4,832 daily bars.
- **Cost:** 5 bps per trade (US ETF baseline) + 10 bps sensitivity.
- Full e2e: `research/bond_carry_e2e.py` (committed data only, deterministic).
- Unit tests: `tests/test_bond_carry.py` (14 tests, including a
  truncation-invariance lookahead check).

## Why it fails the collated acceptance battery

| Gate | Requirement | Observed | Pass? |
|---|---|---|---|
| (I).1 · basket 5-fold OOS Sharpe ≥ 1.0, worst fold ≥ 0 | Sharpe ≥ 1.0 | **-0.07** | FAIL |
| (I).2 · Sharpe ≥ 0.5 net + corr < 0.4 | Sharpe ≥ 0.5 | **-0.07** | FAIL |
| (II) worst fold not catastrophic | ≥ some floor | -0.28 | OK |
| (II) 2× cost survives | Sharpe stays positive | **-0.20** | FAIL |
| (II) 2022 hike positive contrib | > 0 | **-1.8%** | FAIL* |
| (II) parameter stability ≤30% | ≤30% deviation | **494%** | FAIL |
| (II) headline is basket, not single asset | basket | equal-weight | PASS |

\* 2022 vs buy-hold TLT: the strategy loses only −1.8% while TLT itself loses
−32.8%. The **defensive** property is real, but it comes at the cost of no
positive expected return over the rest of the sample — you can't monetize
"less bad" as a standalone book.

## Fold decomposition — post-QE decay is the story

|  fold  |  years covered           |  Sharpe |
|---|---|---|
|  1  |  2007-04 → 2011-08         |  +1.09 |
|  2  |  2011-08 → 2015-12         |  +0.18 |
|  3  |  2015-12 → 2020-05         |  -0.14 |
|  4  |  2020-05 → 2023-11         |  +0.00 |
|  5  |  2023-11 → 2026-06         |  -0.28 |

The signal worked pre-2010 (which is what the Fama-Bliss / Cochrane-Piazzesi
literature documents, all evidence sampled through the early-2000s) and has
decayed monotonically since. Post-QE, the Fed's active management of the
term-premium (LSAP / QT) has anchored the 10y at levels that don't reflect
the private-sector demand for duration. The slope signal reads the wrong
number.

## Parameter sensitivity — the edge is a knife-edge

Four nearby configurations, each 5 bps:

|  carry z-window  |  carry min_periods  |  mom_window  |  Sharpe  |
|---|---|---|---|
|  504 (~2y)       |  180                |  63          |  **-0.26** |
|  756 (baseline)  |  252                |  63          |  -0.07 |
|  1000 (~4y)      |  320                |  63          |  **+0.28** |
|  756             |  252                |  42          |  -0.01 |
|  756             |  252                |  126         |  +0.12 |

Sharpe swings from -0.26 to +0.28 across nearby settings — 494% relative
deviation vs the baseline. This isn't a robust edge; it's noise around zero.
Any "positive" configuration is data-mining.

## Regime breakdown (baseline)

|  window           |  total return  |  Sharpe  |  MaxDD  |
|---|---|---|---|
|  COVID 2020-21   |  +1.7%          |  +0.22   |  -5.0%  |
|  Hike 2022       |  **-1.8%**      |  **-1.35** |  -1.8%  |
|  Steady 2023-25  |  -2.1%          |  -0.23   |  -5.5%  |
|  full (2016-11→)|  -2.1%          |  -0.07   |  -11.0% |

The 2022 defensive behavior is real (the momentum filter kept the strategy
mostly flat while TLT collapsed 33%) but the strategy never earned enough
premium elsewhere to justify carrying that machinery. Just holding cash
would produce the same shape without the operational overhead.

## Correlation matrix

|              |  bond_carry  |  SPY   |  us_equity_ew  |  TLT buy-hold |
|---|---|---|---|---|
|  bond_carry  |     1.00     |  0.05  |     0.04       |   0.39        |
|  SPY         |     0.05     |  1.00  |     0.97       |  -0.14        |
|  TLT buy-hold |    0.39     |  -0.14 |    -0.16       |   1.00        |

The stream is uncorrelated to equities (0.05) and modestly correlated to
TLT beta (0.39, roughly what you'd expect for a strategy that spends ~60%
of the time long TLT). Under the *new* acceptance rules ("low correlation
alone isn't a pass"), the ~0 correlation is not a life-raft.

## What would rescue this direction (conditions for a future rerun)

1. **Combine the carry gate with a stronger driver.** The carry-slope
   z-score is a *filter* (it removes the 2022 disaster), not a source of
   alpha in the modern regime. Compose it with an actually-earning bond
   sleeve — e.g. real-yield mean reversion (10y TIPS anchored to
   long-run inflation) or a duration-timed 60/40 rotation — and re-test.
2. **Total-return prices, not spot.** TLT/LQD/HYG closes here already
   include distributions (the ETFs auto-reinvest); if a follow-up ports
   this signal to underlying Treasury futures the coupon must be added
   explicitly.
3. **Instrument on futures, not ETFs.** Cash bond ETFs pay management
   fees (TLT 15 bps/yr) that compound directly against carry harvest.
   The naive futures roll drops that anchor.
4. **Regime-switching driver.** A model that dis-arms the signal in
   central-bank-anchored periods (measurable via the Kim-Wright term
   premium) and re-arms it when the term structure is market-clearing
   again. This is a research project of its own.

## Machinery that stays useful even though the strategy failed

- `quant.alpha.bond_carry.TermSlopeCarry` — a clean, tested Factor for
  turning any yield-curve slope into a rolling z-score. Reusable for a
  bond-vs-equity rotation or as a feature in a wider model.
- `quant.alpha.bond_carry.build_term_slope` — one-liner for aligning
  two yield series into a slope.
- `quant.strategy.bond_carry.BondCarryTiming` — single-asset Strategy
  contract, useful as an ABC-compliant demo of composing an exogenous
  macro series with a per-asset momentum filter.
- `research/bond_carry_e2e.py` — a template for a bond-basket e2e that
  reuses committed macro data (no live FRED / no network) and reports
  the full acceptance battery in one script.

## Files touched

- `src/quant/alpha/bond_carry.py` (new)
- `src/quant/strategy/bond_carry.py` (new)
- `tests/test_bond_carry.py` (new, 14 tests)
- `research/bond_carry_e2e.py` (rewritten from the stub committed earlier
  in a maintenance round — now driven by committed macro data instead
  of a live FRED fetch)
- `research/rejected/bond_carry.md` (this note)
- `research/BACKLOG.md` (P1 bond carry entry → REJECTED)
