# Intraday momentum — first intraday alpha (Phase 3, 2026-06-28)

The first signal run through the new intraday capability (Phases 1-2: EODHD
intraday data → `IntradayStore` → session-aware backtest + slippage). Candidate:
**market intraday momentum** (Gao-Han-Li-Zhou 2018) — `sign(first-30min return)`
at the +30min mark, hold to close, earn rest-of-day return. Chosen because it is
the one intraday signal with a realistic shot at surviving cost: **one trade/day**
(unlike a per-minute signal, which the Phase 2 smoke showed bleeds to −188 Sharpe).

5m bars, anchor US equity (SPY/AAPL/MSFT), cross-validate BTC. Net of a round-trip
cost, deflated-Sharpe gated (honest `n_trials=3`), cost-swept, regime-checked.
Script: `research/intraday_momentum_e2e.py` (live fetch — intraday isn't committed).

## Result — REJECT (honest)

Sample: 206 trading days (2025-09 → 2026-06; EODHD 5m depth ≈ 10 months on this
window — a real data-depth caveat, deeper history needs forward-accumulation).

| test | result |
|---|---|
| SPY cost ×0.5 | Sharpe −0.46 |
| SPY cost ×1.0 | Sharpe −0.85, **DSR FAIL (P=0.05)** |
| SPY cost ×2.0 | Sharpe −1.62 |
| AAPL / MSFT / BTC @1× | −1.65 / −0.27 / −1.32 |

It is **negative even at half cost**, so this isn't only a cost-wall death — in
this recent sample the first-30min move *reverses* rather than continues (anchor
net Sharpe > 0 on 0/3). Intraday momentum as documented does not show up here.

## Honest reading

- The capability works end-to-end: data → session legs → gated, cost-aware,
  regime-decomposed verdict on real intraday bars. That was the Phase 3 goal.
- The signal fails, consistent with the repo's long-standing finding that
  intraday/microstructure edges die at the resolution + cost a retail stack can
  test (DC, intraday reversal — see `BACKLOG.md`).
- The gross-negative sign *suggests* an intraday-reversal tilt, but flipping the
  sign on the same data is in-sample snooping — not a result. A clean reversal
  hypothesis would need its own pre-registration and a longer (forward-accumulated)
  sample before it counts.
- Biggest constraint surfaced: **5m depth ≈ 10 months, 1m ≈ 120 days** — intraday
  studies are sample-starved until the store accumulates forward. That, plus the
  cost wall, is the real frontier for intraday alpha here.

Phase 3 closes the intraday build: the framework can now *honestly* research
intraday. Finding a surviving intraday edge is a separate, ongoing hunt.
