# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the
codebase. This repo is **single-context**: one canonical glossary + one ADR log at the root.

## Before exploring, read these

- **`CONTEXT.md`** at the repo root — the canonical glossary (one concept, one word; lists the
  synonyms to avoid). Teaching-oriented plain-language explanations live in
  `docs/reference/glossary.md`; the domain panorama is `docs/concepts/domain-model.md`.
- **`docs/adr/`** — read the ADRs that touch the area you're about to work in. Current log:
  `0001` strategy=stack-not-layer, `0002` data stages raw/bars/panel (not lake/L0–L2),
  `0003` embedded data platform (DuckDB+dbt sealed snapshots), `0004` experiment ledger =
  event log, `0005` scout idea funnel, `0006` EODHD raw archive contract, `0007` research-loop
  checkpoint/HITL wraps the CLI, `0008` live = event-driven Nautilus (not LEAN), `0009` canonical
  ledger outside the worktree + git mirror, `0010` Nautilus hard dependency / retire parallel
  abstractions, `0011` DecisionMoment unifies time (Cadence = constructor), `0012` findings carry
  executable probes, `0013` deletion requires RETIRED/OUTDATED/DUPLICATE.

If any of these don't exist for the area you're in, **proceed silently** — don't flag their
absence or suggest creating them upfront. `/domain-modeling` creates terms and ADRs lazily,
when they actually get resolved.

## File structure (single-context)

```
/
├── CONTEXT.md              ← canonical glossary
├── docs/adr/               ← architecture decisions (0001…)
├── docs/concepts/          ← domain-model.md panorama
└── src/quant/
```

There is no `CONTEXT-MAP.md` — this is not a multi-context/monorepo layout. If the project ever
splits into per-context packages, introduce a root `CONTEXT-MAP.md` pointing at per-context
`CONTEXT.md` files and read each relevant one.

## Use the glossary's vocabulary

When your output names a domain concept (an issue title, a spec, a hypothesis, a test name),
use the term as defined in `CONTEXT.md` — e.g. **stack** (not "layer" for the strategy axis),
**raw / bars / panel** (not "lake" / "L0–L2"), one direction = one **family**. Don't drift to
synonyms the glossary explicitly avoids.

If the concept you need isn't in the glossary yet, that's a signal — either you're inventing
language the project doesn't use (reconsider) or there's a real gap (note it for
`/domain-modeling`).

## Flag ADR conflicts

If your output contradicts an existing ADR, surface it explicitly rather than silently
overriding:

> _Contradicts ADR-0002 (data stages raw/bars/panel) — but worth reopening because…_
