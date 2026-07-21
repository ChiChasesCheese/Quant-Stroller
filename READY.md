# READY — qs-aec

**Branch:** `agent/qs-aec-osap-zoo-loader`  
**Worktree:** `/Users/chizhang/Code/quant/.claude/worktrees/qs-aec`  
**Decision:** **NOT implementing** OSAP (Chen-Zimmermann) first-class zoo loader now.  
**PR/push:** none (local commit only, per supervisor).  
**Ticket:** leave **open** + note (prefer leave-open; close after supervisor ack / optional merge).

## Acceptance mapping

| Path | Status |
|---|---|
| Implement `load_osap` + tests + ideas page | **Skipped** (would fake without full PIT inputs) |
| Confirm not doing + document clearly | **Done** |

## Why not now

1. **No `load_osap` exists** — `library.py` only: `load_alpha101` / `load_alpha191` / `load_ta` / `load_tsfresh`.
2. **`compute_library` seam is OHLCV-only** — resolves close/volume/vwap/returns/amount/advN; skips industry/cap/benchmark/FF. OSAP ~212 predictors need PIT fundamentals + field coverage beyond this seam.
3. **Jungle seeds ≠ OSAP zoo** — `seeds_crossmodal.py` has 7 named priors (some cite Chen-Zimmermann EP/SP/roe/growth); definitions-only, not `FactorSpec` catalog origin.
4. **`openassetpricing` package** — precomputed US panels / death-map prior (`research/data_sources_survey.md`); not fornax PIT; wrapping it would fake "CN/US computable zoo".
5. **Honest alternative already landed** — docs-audit demoted OSAP from「CN 可算」; this ticket locks the deferral + reopen criteria.

## Docs / code touched

- `docs/reference/public-alpha-libraries.md` — decision section + table row
- `docs/deep/factor-catalog.md` — OSAP explicitly not among nine origins
- `docs/changelog.md` — capability-boundary entry
- (no `src/` edit — fresh worktree `mypy src` hits pre-existing `untyped-decorator` on web/scheduler; docs already cover seeds ≠ loader)

## Evidence (scoped)

```text
# hermetic: no load_osap
loaders: ['load_alpha101', 'load_alpha191', 'load_ta', 'load_tsfresh']
crossmodal_seeds: 7 [...]
osap_absent: OK

uv run pytest tests/test_jungle_crossmodal_proposer.py tests/test_jungle_proposer.py -q
  → 35 passed
uv run pytest tests/alpha/test_alpha_library.py -q
  → 1 skipped (alphas extra not installed; expected off-host)
```

## Reopen when

PIT panels cover OSAP formula field subset + independent definition transcription + real `load_osap*` + catalog origin + hermetic tests + ideas page (see public-alpha-libraries.md §决策).


## Architecture notes (campaign re-review 2026-07-20)

Deferred OSAP zoo loader — no parallel queue API.

**Deepened this round?** no (freeze / honest deliverable).

## Formal deployment review — 2026-07-20

**Base reviewed:** `a910507ba1dbe5b80cf0b7eb03c99970d6c576b5`  
**Remote:** unpublished; local branch is 2 commits ahead of base.  
**Fresh verification:** 35 passed, 1 expected skip.

**Verdict: READY_LOCAL (docs-only honest deferral).** No runtime capability is claimed or
deployed. Ticket remains open because this review is explicitly forbidden from closing tickets.
