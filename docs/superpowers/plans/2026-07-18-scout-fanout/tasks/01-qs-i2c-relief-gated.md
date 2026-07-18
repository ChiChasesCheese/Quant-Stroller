# Task 01 — `qs-i2c` Relief-Gated QQQ–DIA（TDD）

## Bead

`qs-i2c` — Relief-Gated Relative Rotation

## WIP already in tree

- `src/quant/strategy/relief_gated_rotation.py` (`ReliefGatedRotation`)
- **Missing**: hermetic tests under `tests/`

## TDD seams

1. `target_weights(close)` — gate on/off, long-only sum-to-1, NaN→neutral
2. `gate_weight=0` ≡ naked momentum baseline (same code path)
3. Truncation invariance (lookahead harness)
4. Optional: `from_macro` / `from_macro_panel` wiring with synthetic macro

## Steps (red → green)

1. `bd update qs-i2c --claim`（若未认领）.
2. Write `tests/strategy/test_relief_gated_rotation.py`（或 mirror peer layout）— **先红**.
3. Minimal fixes only if tests expose bugs（实现已基本齐全）.
4. Wire research script or `run_experiment` skeleton with honest `n_trials` / family name `relief_gated_qqq_dia` (or ticket-agreed).
5. Scoped verify:

```bash
uv run pytest tests/ -k relief_gated -q
uv run ruff check src/quant/strategy/relief_gated_rotation.py tests/
uv run mypy src/quant/strategy/relief_gated_rotation.py
```

## Acceptance

- [x] Hermetic tests cover gate blend, baseline identity, truncation
- [x] No network; synthetic panels only
- [x] family 名单一；对照裸 benchmark 的增量叙事写在 docstring/research note
- [x] `TODO.md` row 01 → `[x]`

## Out of scope

Nautilus / `book_e2e`（留给 task 11）；改成交语义。
