# Task 06 — `qs-2lk` New scout source（single source）

## Bead

`qs-2lk`

## Seams

1. `quant.scout.sources` fetcher ABC peer
2. Hermetic fixture → normalized insight items

## Steps

1. Pick **one** source only: OpenAlex **or** announcement RSS.
2. Mirror existing source adapter + test (`mirror-adapter-test` skill).
3. Wire into scout fanout config without breaking arXiv/GitHub.

## Acceptance

- [x] One fetcher + hermetic tests (`openalex_recent` + `tests/scout/test_scout_openalex.py`)
- [x] `uv run quant insights` still works (or documented) — `--help` ok; OpenAlex opt-in via `scout(openalex_max>0)`
- [x] `TODO.md` row 06 → `[x]`
