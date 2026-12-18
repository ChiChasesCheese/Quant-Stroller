# Scout idea funnel: raw idea event log → agent review → prioritized ticket / reject

2026-07-14. This generalizes ADR-0004's "event log vs derived projection" principle from the
experiment ledger **to the scout idea funnel**. Current state: scout can harvest arXiv/GitHub/
video/social media, but "distill + land" (steps 3 and 4 in CLAUDE.md) is **entirely manual by
an agent**: not reproducible, rejected ideas leave no trace, tickets get duplicated,
`file_ticket` priority is always hardcoded `-p 2` and has **zero production callers**; the
`insights` six buckets are a keyword heuristic + a **per-day mutable single-file
read-modify-write** (flagged as write-contention anti-pattern C during ADR-0004's survey). The
ask: scout output that is **easier to maintain, can be reviewed by an AI agent, and where a raw
idea is automatically turned into a "prioritized ticket / reject"**.

## Decision

Following ADR-0004's principle, the idea funnel is fixed as a four-stage pipeline of
**deterministic rails + agent judgment** (module `quant.scout.triage`):

1. **Raw idea event log (write model)**: ideas from every source are normalized into `RawIdea`,
   with `idea_id = content-hash(source + natural key)`, giving an **idempotent harvest** (the
   same paper fetched again = same id = skipped), one immutable file per idea
   `research/ideas/raw/<idea_id>.json`. **This fixes the mutable-single-file anti-pattern of
   `insights`** (lock-free parallel writes, can be pushed straight to main, isomorphic to the
   ledger).
2. **Triage verdict log (write model)**: one immutable `Verdict` per idea,
   `research/ideas/verdicts/<idea_id>.json`. **Rejects are recorded too** (seen, said no, and
   why): audit + prevents duplicate review.
3. **triage-queue (derived projection / read model)**: the set difference raw minus verdicts =
   ideas not yet reviewed.
4. **Projection outlets**: `accept` → a bd ticket (**using the priority the agent decided, not
   hardcoded 2**; `idea_id` as `--external-ref` tracing back to the raw event); `reject`/`hold`
   → verdict archive only.

**The seam: Python provides the verbs, the agent provides the judgment.** The three CLIs
`scout-harvest` / `triage-queue` / `triage-apply` are deterministic, testable rails; the middle
part, "score against the rubric, set priority, accept/reject", is done by a (scheduled) agent.
The six-bucket keyword heuristic is **demoted to a `bucket` hint field on `RawIdea`** and is no
longer a decision.

## Why not ...

- **Keep agents distilling + landing by hand**: not reproducible, no trace (rejected ideas are
  simply lost), not idempotent (duplicate tickets), priority always 2. This is exactly the status
  quo to eliminate.
- **Let the `insights` six-bucket keyword classification be the decision**: a keyword bucket is
  a **coarse methodological screen**, not accept/reject. The real judgment needs to understand
  the mechanism and connect to repo context (existing tickets / ledger family verdicts / the
  strategy graph memory); that is LLM/agent work, not what substring matching can do.
- **Put the triage projection in warehouse/dbt (ADR-0003)**: YAGNI. `triage-queue` is the set
  difference of two small logs (the same nature as the scoreboard, see ADR-0004) and trivial in
  Python; the event log itself **does not go into dbt**.
- **Scheduling via GitHub Actions cron / `CronCreate`**: Actions has no LLM judgment layer, and
  the cloud egress proxy blocks GitHub-wide search (sessions are bound to the authorized repo);
  `CronCreate` is session-only, vanishes when the process exits, and is not durable. We choose a
  **scheduled cloud agent (routine)**: what runs on schedule is **the agent itself, which can
  judge**; arXiv/video/social media are available in the cloud, and the GitHub source degrades
  gracefully to empty.

**The best path for a hedge-fund-with-agents**: sources → analyst agent reviews against a rubric
→ PM queue (prioritized tickets), rejects archived and auditable. Deterministic rails guarantee
reproducibility + idempotence + traceability, and the agent only judges. This ADR is that
division of labor landed in code.

## Consequences

- New module `src/quant/scout/triage.py` (`RawIdea` / `Verdict` / event-log read-write /
  `triage_queue` / `apply_verdict`); new CLIs `quant scout-harvest` / `quant triage-queue` /
  `quant triage-apply`.
- Lands in `research/ideas/{raw,verdicts}/`: machine archive, idempotent, can be pushed straight
  to main (same treatment as `research/ledger`, per the CLAUDE.md research-data-zone convention).
- The `insights` six-bucket heuristic archive is **kept for the curated path** (`post_insight`,
  insights hand-written by a human/agent); **the main path for auto ideas moves to the raw event
  log + triage**. `insights`' per-day mutable single-file write contention (ADR-0004's C) is
  listed separately as a backlog candidate (changing granularity to per-item immutable appends
  removes it) and is not forcibly split here, to avoid touching the existing dependencies of the
  dashboard and docs.yml on `research/insights/**`.
- Scheduling: a **scheduled cloud agent routine**: `harvest → triage-queue → review each against
  the rubric → triage-apply`. This is where "agent-level" automation lands.
- CONTEXT.md adds terms: **raw idea / triage / verdict (idea-review sense) / idea funnel**.
- This ADR builds on ADR-0004 (ledger event log / derived projection) and is the second instance
  of the same principle; together they establish the repo-wide pattern "make the source of truth
  an immutable event log, and do not treat projections as sources of truth".
