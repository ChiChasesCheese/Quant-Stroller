# Task 05 — `qs-16q` Expiry-day intraday structure

## Bead

`qs-16q`

## Seams

1. Expiry calendar helper (US ETF options/index) — pure function
2. Intraday window signal on synthetic 5m bars
3. Pre-trade gross ≥ 2× spread check helper

## Steps

1. Probe EODHD 5m / fornax; if FAIL → ship calendar + cost helper + tests only.
2. Single pre-registered hypothesis; no formula mining.

## Acceptance

- [x] Hermetic calendar/cost tests (`tests/test_expiry_day.py`, 9 passed)
- [x] Data readiness note (PASS path or SKIP) — live SKIP: no EODHD 5m / empty IntradayStore; synthetic REJECT via cost wall
- [x] `TODO.md` row 05 → `[x]`
