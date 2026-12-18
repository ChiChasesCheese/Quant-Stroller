---
description: LLM semantic reconciliation. Three parallel audits of where docs diverge from the code/data as shipped, producing revisions and refreshing the freshness registry (docsgov's AI layer; semantic drift the machine gates cannot catch belongs to it)
---

Run one round of **semantic docs reconciliation** on this repo. The deterministic checks
(reference existence / ideas coverage / review deadlines) are already enforced in CI by
`uv run python -m quant.docsgov all`. This command handles only the **semantic layer** the machine
gates cannot catch: numbers that disagree with their source, retired capabilities described as
shipped, drifted signatures/parameters, and obvious filler.

## Steps

1. **Run the machine gates first**: `uv run python -m quant.docsgov all`. If anything FAILs, fix
   it before continuing.
2. **Establish the "current facts list"**: read the last 2 weeks of entries in `docs/changelog.md`
   + `git log origin/main --oneline -20`, and list the current facts this round audits against
   (engine list, deleted modules, new capabilities, data baseline status).
3. **Three-way parallel fan-out** (Explore agents, very thorough, report only and change no
   files; include the step 2 facts list in the prompt):
   - Track A: `docs/concepts/` + `docs/deep/`. Focus: do measured numbers match their `research/`
     source files (number drift is the hallucination hotspot), and conclusions overturned by
     later research;
   - Track B: the remaining docs directories + `mkdocs.yml` nav consistency. Focus: current-state
     pages (capabilities/module-graph/for-agents) that disagree with the code, and API signature
     drift (check against the `src/quant` source);
   - Track C: the head-of-file status claims in `CLAUDE.md` / `README.md` / `CONTEXT.md` /
     `research/**/*.md`. Focus: items still marked TODO but done, references to deleted files,
     invalid premises.
4. **Consolidate and execute**: handle by "rewrite stale / align numbers to source / delete
   filler"; history pages (diary/adr/old changelog entries) are annotated, not rewritten. After
   the revisions `uv run --extra docs mkdocs build --strict` must be green.
5. **Refresh the review stamps**: for each registered page checked this round,
   `uv run python -m quant.docsgov touch <docs/page.md>`; if you find a new current-state page
   worth putting under governance, add it to `freshness.pages` in `config/docsgov.json`.
6. **Wrap up**: rerun `docsgov all` until clean -> commit per the doc-knowledge flow (touch only
   docs/backlog; the commit message states the audited scope and the findings count).

## Cadence

The freshness gate's window (45-90 days) is this command's natural alarm: when CI shows a
freshness-warn, run a round. With no warn there is no need to run it proactively: the machine
gates backstop day-to-day, and this command only does a deep clean once semantic drift has
accumulated.
