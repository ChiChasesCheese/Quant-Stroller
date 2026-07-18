# Task 11 — Book A assembly（overnight + FX value + RP + overlay）

## Goal

拼装可交易核心 book；验证 `gate_book` + `book_e2e_check`（$0.5M）。

## Seams

1. `gate_book(pod_returns, ...)`
2. `book_e2e_check(weights, bars_by_code, market=..., starting_balance=500_000)`
3. Overlay stack=`overlay` vs naked benchmark Δ（align `qs-oqi` semantics if present）

## Steps

1. Reuse PASS families: `overnight_anom_ts_etf`, `fx_value_full`, `risk_parity`, VRP/macro overlay.
2. Script under `research/` (or extend existing `final_book_e2e` carefully — avoid crowded tsmom).
3. Correlation / div_ratio checks documented.

## Acceptance

- [x] Script runnable on available data (fornax or baseline closes)
- [x] Research book gate result recorded (PASS/REJECT OK)
- [x] `TODO.md` row 11 → `[x]`

## Out of scope

New alpha formulas; smallcap combo; multi-currency books (`qs-vfx`).
