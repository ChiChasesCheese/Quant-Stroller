# Rebalance timing luck — mini-design (2026-07-11)

## Problem (Corey Hoffstein, "Rebalance Timing Luck")

Every monthly-rebalanced family in this repo rebalances on a *single* intra-month
date (the first trading day of the month — see `alpha.cross_section._month_start`).
The *same* monthly signal, rebalanced on a different intra-month day (1st vs 10th vs
last trading day), produces a materially different Sharpe/return path. That dispersion
is **luck, not alpha**: it is variance injected purely by an arbitrary calendar choice.

Hoffstein's fix: split capital into `K` **overlapping tranches**, each rebalancing on a
different, evenly-staggered intra-month day, and hold the average book. The timing
variance of the averaged book falls like ~`1/√K`. Zero new data, zero new alpha, does
not consume an `n_trials` budget — this is a *diagnostic + construction* tool, not a
new factor family.

## Deliverables (both pure, strictly causal, zero new data)

1. **Diagnostic** `timing_luck_bandwidth(daily_target, returns, *, offsets, periods_per_year)`
   → `TimingLuckResult`: for each intra-month rebalance offset (0 = first trading day,
   1 = second, …), rebuild the held book and score its annualized Sharpe. Reports the
   per-offset Sharpe series plus **bandwidth = max − min** and the std across offsets.

2. **Construction** `tranche_weights(daily_target, *, offsets)`: average the per-offset
   held-weight panels → one timing-luck-reduced book. `offsets=[o]` (K=1) degrades
   exactly to the single-point book on offset `o` (backward compatible).

Supporting primitive: `rebalance_on_offset(daily_target, offset)` — sample a
daily target-weight panel on the offset-th trading day of each month and hold
(ffill) until the next rebalance.

## Seam & file domain

New pure functions live in a **new module** `src/quant/portfolio/timing_luck.py`
(alongside the other pure weight transforms in `construction.py` / `sizing.py`). The
input contract is a **daily target-weight panel** `(date × code)` — "what the strategy
would hold if it rebalanced today" — which the caller computes causally (e.g. a top-k
momentum panel). Decoupling from any specific signal keeps these market-agnostic and
composable, exactly like the rest of `quant.portfolio`.

- Touch: `src/quant/portfolio/timing_luck.py` (new), `tests/backtest/test_timing_luck.py` (new),
  `research/timing_luck_e2e.py` (new), this spec, `docs/changelog.md`,
  `research/backlog/experiment.md`.
- Do **not** touch `src/quant/portfolio/sizing.py` (parallel agent), `src/quant/risk/`,
  `src/quant/core/cost_model.py`, `config/markets/`.

## Causality

- **Rebalance mask** counts trading days *elapsed since the current month's first bar*
  (offset-th day of the month). Purely backward-looking, so — unlike a "last day of
  month" rule — it never shifts when future bars are truncated (the same reason
  `_month_start` counts from the front). A month shorter than `offset+1` trading days
  simply skips its rebalance and carries the prior book forward (still causal).
- **Holding** is `ffill` of the sampled targets — only past rebalances feed a weight.
- **Scoring** uses `weights.shift(1) * returns` (yesterday's book earns today's return).
- Lookahead reflex test: truncating future rows leaves every past weight unchanged.

## Acceptance

- Strong intra-month timing dependence ⇒ bandwidth ≫ 0; no dependence ⇒ bandwidth ≈ 0.
- `tranche_weights` with `offsets=[o]` == `rebalance_on_offset(·, o)` (K=1 backward compat).
- Phase dispersion of the K-tranche book's metric decreases monotonically in K
  (timing variance < single point for K>1).
- Committed US 12-1 momentum sleeve (90-name `market_data/` baseline): report the
  measured Sharpe bandwidth; >0.2 ⇒ recommend tranche-ing into book engineering.
- Dataviz: Sharpe-vs-offset curve + single-point vs K-tranche equity/Sharpe compare.
