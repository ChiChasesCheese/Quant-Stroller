# Task 02 — `qs-wkf` Index reconstitution flow（TDD + research 收口）

## Bead

`qs-wkf` — family `index_reconstitution`

## WIP

- `src/quant/alpha/index_reconstitution.py`
- `tests/test_index_reconstitution.py`
- `research/pods/podB_index_recon/`

## Seams

1. `membership_panel` / `reconstitution_events` — causal first difference
2. `index_flow_signal` — truncation invariance; US short vs CN long-only legs
3. Research e2e → `run_experiment` with PIT constituents (fornax)

## Steps

1. Claim `qs-wkf` if needed.
2. Ensure existing tests green; add any missing CN `trade_mode` case.
3. Harden `research/pods/podB_index_recon/eval.py`（或等价）→ ledger 写入诚实 `n_trials`.
4. On fornax (or documented skip): PIT `sp500_constituents` path smoke.

```bash
uv run pytest tests/test_index_reconstitution.py -q
uv run ruff check src/quant/alpha/index_reconstitution.py tests/test_index_reconstitution.py
```

## Acceptance

- [x] Unit tests green; truncation gate covered
- [x] Research path documented; PASS/REJECT either OK
- [x] `TODO.md` row 02 → `[x]`
