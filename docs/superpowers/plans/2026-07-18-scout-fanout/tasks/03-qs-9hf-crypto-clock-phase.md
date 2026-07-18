# Task 03 — `qs-9hf` Crypto clock-phase alpha（TDD）

## Bead

`qs-9hf` — origin:scout

## Seams

1. Phase feature builder: bar timestamp → clock bucket (hour / 5m / 15m) — causal
2. Signal / Factor: phase dummies → forward return predictability (synthetic first)
3. `run_experiment(..., session_aware=True)` + full `cost_profile`

## Steps

1. Confirm IntradayStore / EODHD key; if unavailable → implement hermetic unit layer only + document SKIP for live.
2. TDD: synthetic 1m/5m bars with planted phase effect → detect; scrambled clocks → null.
3. Cost wall: document single-trade gross ≥ 2× spread rule.
4. Distinct from rejected `intraday_reversal_*` in family name + docstring.

```bash
uv run pytest tests/ -k clock_phase -q
uv run ruff check src tests -k clock 2>/dev/null || true
```

## Acceptance

- [x] Hermetic tests prove phase encoding + no lookahead
- [x] Live path SKIP with clear reason OR research REJECT/PASS logged
- [x] `TODO.md` row 03 → `[x]`
