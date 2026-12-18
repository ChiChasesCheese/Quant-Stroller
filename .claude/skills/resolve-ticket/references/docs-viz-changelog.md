# Dataviz + Docs + Changelog + wrap-up: detailed guide

## Dataviz

**Read the dataviz skill before drawing any chart** (a skill available in this repo, covering
palette / form heuristics / light and dark themes).

Pick charts and destinations by ticket type:

| Ticket type | Standard charts (mandatory) | Destination |
|---|---|---|
| Strategy ticket | equity curve (vs benchmark), per-fold Sharpe bars (worst fold marked), regime breakdown, correlation heatmap against existing books | figures in `research/<name>.md` + PR body |
| Architecture/pipeline-change ticket | old-vs-new equity overlay, diff waterfall (item-by-item attribution), a mandatory deliverable on par with the comparison JSON | `research/<name>_compare` artifacts + PR |
| Report/frontend ticket | follow the web console's existing report style (the `quant.reports` TESTED pure layer produces the data; the frontend only renders) | `src/quant/web/` + `frontend/` |
| S ticket (pure fix/docs) | may be exempt (no behavioral numbers to compare) | n/a |

Principle: a chart is the **readable form of a receipt**, not decoration. Every chart must answer
one of the acceptance criteria. Unflattering numbers such as the worst fold and the 2x cost line
must appear in the chart; drawing only the headline is not allowed. An architecture ticket's
chart must make it readable at a glance in which segment/stage the old-vs-new difference arises;
pasting a single total-difference number is not enough.

## Docs (where the doc-knowledge discipline hooks into the pipeline)

Route by knowledge type:

1. **Capability-boundary change** (new gate / new data layer / new engine / major fix) -> add an
   entry at the top of `docs/changelog.md`. Format: date + one sentence on "what changed, why it
   matters, where to read the details", linking to the deep page/spec without repeating the body.
   **Hard convention: in the same PR as the code.** There is no "backfill the changelog later".
2. **Strategy idea** (PASS or REJECT) -> `docs/ideas/<idea-name>.md`, using
   `docs/ideas/_template.md` (written for zero-background readers, links the glossary, states
   measured conclusions honestly) + one row each in the `mkdocs.yml` nav and the
   `docs/ideas/index.md` table. **Rejected ideas get written up too.**
3. **Settled methodology** -> `docs/concepts/` (zero-background) or `docs/deep/` (in-depth);
   link existing pages rather than repeating them.
4. **New candidate feature** (a gap found while working this ticket) -> `bd create "<title>"
   --acceptance "<acceptance>" --deps discovered-from:qs-xxx -l module:<name>,type:<eng|research>`.
   This is the pipeline feeding itself: every solved ticket should leave the ticket store richer,
   not poorer (writing `- [ ]` back into md is forbidden).

Gates (all green before the PR wrap-up):

```bash
uv run python -m quant.docsgov all                 # reference existence / ideas coverage / freshness machine gates
uv run --extra docs mkdocs build --strict          # zero broken in-site links
```

Note: **publishing the docs site is manual** (the `.cf-deploy-trigger` sentinel); merging a PR
does not update the site. Touch the sentinel file only when the user explicitly asks to publish.

## PR body template

```markdown
## Ticket
<qs-ticket-id + title/AC excerpt from `bd show`; link to the narrative anchor research/backlog/<module>.md>

## Acceptance criteria, ticked off one by one
- [x] <criterion 1> -- <evidence/receipt location>
- [x] <criterion 2> -- ...

## Receipts
<audit_bars JSON / old-vs-new comparison table / all-fold Sharpe table (worst fold marked) / 2x cost row>

## Charts
<equity/fold/comparison charts>

## File domain
<the list declared in the design; the actual diff matches it>

## docs
changelog entry: <link> · ideas page: <link or N/A> · docsgov+mkdocs strict: green
```

## Merge and write-back (strictly per CLAUDE.md's merge discipline)

**The PR is an ongoing conversation surface, not the delivery endpoint.** The systems with the
best merge rates (Copilot/Devin/OpenHands) all feed CI failures and review comments back to the
agent loop automatically until merge; requirement changes after a ticket is claimed also go
through PR comments (ticket-snapshot semantics), and the ticket is not edited afterwards.

1. Push -> open a **draft** PR -> `uv run python -m quant.review sync --pr <N> --json` +
   `python -m quant.review merge-gate --pr <N>` (see `/consume-review`): fix this repo's CI
   failures round by round; handle human comments where possible; treat Bugbot quota/unavailability
   as noise: **a green CI is enough to merge** (never block on Bugbot).
2. CI **fully green** (not pending) + conflicts resolved + one more check that main has no
   same-function implementation -> code PRs **squash+merge**; docs-only PRs **rebase merge**.
   Merge only your own session's PRs.
3. Close the ticket: `bd close qs-xxx --reason "PR#N + one-sentence conclusion"` (a fail ticket's
   reason carries REJECTED + revival conditions) -> `bd export > research/backlog/tickets.jsonl`
   + `bd dolt push`. The verdict **narrative** goes into `done-and-rejected.md` / the module md
   archive as before: bd holds status, md holds narrative.
4. Data-zone artifacts (ledger parquet / insights JSON) may be pushed straight to main per
   `research/README.md` (idempotent + rebase retry, never force-push, the commit contains only
   data-zone files).
