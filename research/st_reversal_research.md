# 1-week short-term reversal: a cost/liquidity capacity test (HONEST REJECT)

**Question.** The 1-week short-term reversal (long recent 5-day losers, short winners) looks
great on paper but is notoriously killed by transaction costs and illiquidity. Does it survive
honest cost/liquidity-aware validation on the committed US-equity baseline? This is fundamentally
a **cost-vs-alpha capacity** question.

**Run it:** `uv run python -m research.st_reversal_research`

## Setup (no network, committed data only)

- **Data:** daily `close` + `volume` from `market_data/us/stock/` via `CsvBarStore`, 2008-01 →
  2022-12 (3,777 trading days).
- **Universe:** 27 liquid large-caps (single names only; ETFs dropped — this is single-name
  reversal): mega-cap tech, pharma, staples, banks, energy.
- **Signal (strictly causal):** `signal_t = -(trailing 5-day return)`. Cross-sectionally demeaned
  (dollar-neutral), normalized to gross 1 (`Σ|w| = 1`), lagged one day (`.shift(1)`) before
  earning the next day's return. Nothing forward-looking.

## Result — the gross → net collapse

| metric | value |
|---|---|
| one-sided turnover / day (`portfolio_turnover`) | **0.316** (~80× book replacement / yr) |
| **gross** annualized return | +2.0% |
| **gross Sharpe** | **+0.13** |
| cost drag @ 5bps (`cost_drag`) | **+8.0% / yr** |
| **net Sharpe @ 5bps** | **−0.43** |
| cost drag @ 10bps (`cost_drag`) | **+15.9% / yr** |
| **net Sharpe @ 10bps** | **−1.00** |

The turnover is the whole story. A 5-day signal decays in days, so the book replaces ~32% of its
gross notional *every single bar* (~80× a year). At a benign 5bps one-way cost that is an 8%/yr
drag; at 10bps it is 16%/yr. The gross alpha here is only ~2%/yr, so even a mild cost assumption
turns a marginally-positive gross Sharpe **negative**, and a realistic 10bps drives it to −1.0.

**Honest note on the gross side:** on this deep, liquid large-cap universe the gross Sharpe is
already weak (+0.13, PSR 0.70 < 0.95, MinTRL 145y ≫ 15y observed — *not* significant even before
costs). The textbook "spectacular gross reversal" lives in small/illiquid names with wide
bid-ask spreads; restricting to names a desk can actually trade at size already bleeds most of
the gross edge **before** the cost drag finishes it off. That is the capacity lesson, not a bug.

## Liquidity (Amihud illiquidity, impact per $1M traded)

| | names (illiq) |
|---|---|
| **most liquid** | AAPL (2.2e-6), MSFT (5.5e-6), XOM (8.1e-6), JNJ (8.1e-6), JPM (9.4e-6) |
| **least liquid** | MDT (3.0e-5), TXN (3.2e-5), AXP (3.4e-5), NVDA (6.0e-5), AMD (2.4e-4) |

Even within this "all large-cap" set the impact-per-dollar spans **~100×** (AAPL vs AMD). Reversal
mechanically over-weights the names that *moved most* over the trailing week — disproportionately
the higher-volatility, less-liquid names (AMD, NVDA), exactly where realized trading cost is
highest. So the 5/10bps flat cost above is, if anything, **optimistic**: the trade concentrates
in the most expensive-to-trade names, which would push the effective cost (and the drag) higher.

## Honesty battery (`honesty_report`, n_trials = 10)

| series | naive Sharpe | Lo Sharpe | PSR | MinTRL vs obs | haircut → surviving | significant |
|---|---|---|---|---|---|---|
| GROSS | +0.14 | +0.13 | 0.701 | 145y vs 15y | 100% → +0.00 | **False** |
| **NET@5bps** | **−0.43** | **−0.40** | **0.049** | ∞ vs 15y | 100% → +0.00 | **False** |

The verdict is taken on the **net** series, the only one a desk could trade. Net Sharpe is
negative, PSR ≈ 0.05 (the probability the true net Sharpe > 0 is ~5%), the required track record
is infinite (a negative-Sharpe strategy never becomes significantly positive), and the
Harvey-Liu haircut at 10 trials removes 100% of it.

## Verdict — **REJECT**

This is the classic **"great gross, dead net."** Even granting the most charitable reading of the
gross side, realistic transaction costs on an ~80×/yr-turnover book annihilate the edge: net
Sharpe is **−0.43 @ 5bps** and **−1.00 @ 10bps**. The honesty battery on the net series confirms
it (PSR 0.05, infinite MinTRL, 100% haircut). Short-term reversal does **not** survive honest
cost/liquidity-aware validation on the committed liquid-large-cap baseline — it fails the
capacity test, exactly as the literature warns. No tradeable net edge here.
