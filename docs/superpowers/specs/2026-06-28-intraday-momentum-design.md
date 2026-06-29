# Intraday capability — Phase 3: first intraday alpha (intraday momentum)

_2026-06-28. Status: approved, in implementation. Final phase of the 1min build._

## Why this signal

Phases 1-2 made the framework able to fetch and honestly backtest intraday with
slippage. Phase 3 exercises that on a *real* documented intraday alpha and reaches
an honest verdict. The repo's prior is harsh — microstructure/intraday alpha has
died at the cost wall every time (DC, intraday reversal). So the first candidate
must be the one with the best shot of *surviving cost*: **intraday momentum**
(Gao, Han, Li, Zhou 2018, "Market Intraday Momentum") — the first half-hour
return predicts the last half-hour / rest-of-day return. It is documented across
SPY and many assets, and crucially **low-turnover (one decision per day)**, so it
isn't bled to death by per-bar spread the way a per-minute signal is (the Phase 2
smoke showed a per-minute reversal at −188 Sharpe).

## Hypothesis & rule

For each trading day, from intraday bars (5m, which has ~600-day depth vs 1m's
~120 — a far better sample):

- `r_first` = return over the first 30 minutes after the open.
- `r_rest` = return from the +30-minute mark to the close (the tradeable leg).
- Rule: at the +30-min mark take `position = sign(r_first)` (or scaled), hold to
  close; daily strategy return = `position · r_rest − round_trip_cost`.

Anchor on US equity (SPY + a couple of liquid names); cross-validate on crypto
(BTC, using a fixed daily "open" anchor since 24/7 has no session) — per the
project rule that traditional markets anchor and crypto only confirms.

## Method (honest, reuses the discipline tooling)

This is a once-a-day decision derived from intraday structure, so it is evaluated
as a **daily return series**, not bar-by-bar — the Phase 2 bar engine is for
bar-level strategies (exercised by the smoke). Discipline:

- **Causal**: `r_first` is known at the +30-min mark; the position is taken there
  and earns `r_rest` strictly after. No lookahead.
- **Cost**: subtract a realistic round-trip cost (two legs: enter at +30min, exit
  at close) sized from `backtest.slippage` / the market's `slippage_bps`. Report a
  **cost-sensitivity** sweep (0.5×, 1×, 2× cost) — intraday verdicts live or die here.
- **Significance**: Deflated Sharpe via `experiment.stats`
  (`probabilistic_sharpe_ratio` / `expected_max_sharpe`) with honest `n_trials`
  (the variants tried), and `regime_breakdown` over 2020/2022 on the daily series.
- **Verdict**: PASS only if it clears DSR net of ≥1× cost on the anchor AND holds
  sign on at least one cross-market. Otherwise an honest REJECT — still a valid
  capability demonstration and a ledger row.

## Components

- `research/intraday_momentum_e2e.py`: fetch 5m bars (Phase 1), build `r_first` /
  `r_rest` per day per symbol, run the rule, cost-sensitivity + DSR + regime,
  print an honest verdict. Live fetch (intraday not committed).
- A small reusable helper for the first-N-minute / rest-of-day decomposition lives
  in the script (promote to `alpha/` only if it earns its keep).

## Testing

The mechanics (session handling, slippage, fetch, stats) are already unit-tested
in Phases 1-2 and `experiment`. Phase 3 is a research e2e, not new library
surface, so it adds a focused test only if it introduces a reusable function: a
unit test for the first-N-min/rest-of-day decomposition (causal, correct split).
`mypy`/`ruff`/suite stay green.

## Scope / YAGNI

In: one intraday-momentum study, anchor + crypto cross-val, gated + cost
sensitivity, honest verdict. Out: a per-minute alpha hunt, options/order-flow
data, live deployment. If intraday momentum REJECTs at cost, that closes Phase 3
honestly — the deliverable is the *capability exercised*, not a guaranteed edge.
