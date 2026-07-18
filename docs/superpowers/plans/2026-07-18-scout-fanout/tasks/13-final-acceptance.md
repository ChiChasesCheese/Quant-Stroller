# Task 13 — Final acceptance review

## Goal

对照 `TODO.md` Global acceptance；跑测试闸；修 build/lint 错误。

## Commands

```bash
uv run pytest tests/test_index_reconstitution.py tests/ -k "relief_gated or index_recon or clock_phase or rmt or tsbootstrap" -q
uv run ruff check src/quant/strategy/relief_gated_rotation.py src/quant/alpha/index_reconstitution.py
uv run ruff format --check src/quant/strategy/relief_gated_rotation.py src/quant/alpha/index_reconstitution.py
uv run mypy src/quant/strategy/relief_gated_rotation.py src/quant/alpha/index_reconstitution.py
```

Expand to full `uv run pytest` / `ruff check .` / `mypy src` before merge waves.

## Acceptance

- [x] All task rows `[x]` or explicitly deferred / blocked with note (04 DEFER; 12 rebuild PASS + OHLC audit still FAIL)
- [x] No failing tests in scoped suite
- [x] Master `TODO.md` progress table accurate
- [x] This row → `[x]`
