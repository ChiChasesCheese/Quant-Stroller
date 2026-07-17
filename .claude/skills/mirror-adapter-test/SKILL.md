---
name: mirror-adapter-test
description: >-
  Writes a new pytest by mirroring an existing adapter/test file in this repo
  (tests-as-spec). Use when adding tests for a DataSource/Factor/Strategy/Broker
  adapter, CLI wiring, or any glue layer; or when the user says mirror test,
  copy test pattern, or tests as the spec.
---

# mirror-adapter-test

Goal: add tests that match this repo's contract style — **read an existing test first,
copy its shape, change only what the new surface requires**. Zero network.

## Steps

1. **Identify the target** under `src/quant/…` (module / class / CLI command).
2. **Pick a mirror** — nearest existing file under `tests/`:
   - DataSource → `tests/data/test_*_src.py` or similar vendor adapter test
   - CLI → `tests/cli/test_cli.py`
   - Factor → `tests/alpha/test_alpha*.py` / cross-section peers
   - Broker → `tests/broker/`
   - Storage → `tests/data/` store read/write/coverage tests
   See `tests/README.md` + `tests/LAYOUT.tsv` for package map.
3. **Read the mirror end-to-end** before writing. Note:
   - fake bars helper shape (`ts, open, high, low, close, volume`, UTC)
   - `tmp_path` + env + `settings.cache_clear()` if settings touched
   - `unittest.mock.patch` targets (never real network)
   - assertion style and exit codes
4. **Write the smallest failing test** for one behavior (TDD). Name = spec
   (e.g. `test_rejects_unsupported_market`).
5. **Implement or wire** only if the user asked for production code; otherwise stop at red/green on tests for existing code.
6. **Accept**:

```bash
uv run pytest tests/<new_or_touched_file>.py -q
uv run ruff check tests/<file>.py
```

## Hard rules

- No network. Patch at the source/broker boundary.
- Do not invent a parallel harness if `run_experiment` / CliRunner / store fixtures already cover the path.
- Do not reorganize the whole `tests/` tree unless that is the explicit task.
- Prefer one behavior per test function.

## Handoff blurb (paste when done)

```
Mirror: tests/<mirror>.py
Added: tests/<new>.py :: <test_names>
Accept: uv run pytest tests/<new>.py -q  → exit 0
```
