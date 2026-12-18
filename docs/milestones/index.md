# Milestones

> A **milestone** is the full retrospective of one **large research/engineering sprint** in the
> framework's evolution. It is not a single verdict (those go in the [research log](../research-log.md))
> and not a single capability entry (those go in the [changelog](../changelog.md)). It pulls together all
> the **findings, experiments, architecture design and improvements, and lessons** from a run spanning
> many batches, so that future agents and humans can look back at how we got here, which pitfalls we hit,
> and what we kept.

Each milestone is self-contained and covers:

- **Overview**: what the sprint did, and the conclusion in one sentence.
- **Research findings**: which cells were added to the death map, and whether there is a lead.
- **Experiment list**: which pods/probes were run, and the honest verdict for each.
- **Architecture design and improvements**: the engineering work kept to support the run (reusable assets).
- **Lessons**: pitfalls and fixes at three levels: research discipline, engineering orchestration, collaboration process.

## Contents

| Date | Milestone | In one sentence |
| --- | --- | --- |
| 2026-07-21 | [v0.4 gate completion · self-exposed build defect · review wave](2026-07-21-v0.4-gate-stack-and-review-wave.md) | Six gate tools were used in anger as soon as they landed and caught **our own build defect** (dollar-neutral is not beta-neutral; the negative Sharpe came entirely from unhedged short beta); verdicts were withdrawn and re-examined, still all REJECT but with corrected reasons; 36 Cursor PRs were gate-reviewed one by one (6 real bugs); architecture constraints were mechanized (import-linter / AST graph / anti-self-registration contract) |
| 2026-07-20 | [The top-escape line, end to end: from a Xiaohongshu meme to an honest REJECT](2026-07-20-taotop-honest-reject.md) | One viral post went the whole way in a single day: spec, 3 pipelines, evaluation bench, REJECT in all four markets; six architecture TODOs closed out (#368–#373); the phantom gate learned to tell a real crash from a fake step (#402) |
| 2026-07-19 | [v0.3 weekly summary (all work + gaps)](2026-07-19-v0.3-week-review.md) | Warehouse + reconciliation + Alpha-Fleet wrapped up; capability surface versus the HF×AI gap |
| 2026-07-19 | [EODHD full-tier Data Warehouse + governance/monitoring](2026-07-19-eodhd-data-warehouse.md) | From a "12/65 gap map" to a replayable data warehouse: full-tier archive (65 exchanges + bulk/fundamentals/news) as a long-running job on fornax + cron health monitoring + a live monitoring page; crossmodal sentiment axis e2e all REJECT; 6 PRs merged fully autonomously |
| 2026-07-18 | [Alpha-Fleet full-power fan-out](2026-07-18-alpha-fleet.md) | 8 pod-runs over 3 batches, all REJECT (F earnings-preannouncement drift is a near-miss); kept an isolated-deploy idempotent fleet harness + the OpenBB data-source unlock |

## Related pages

| Direction | Pages |
|---|---|
| Upstream | [Home](../index.md) · [Changelog](../changelog.md) |
| Downstream | [v0.3 weekly](2026-07-19-v0.3-week-review.md) · [EODHD warehouse](2026-07-19-eodhd-data-warehouse.md) |
| Same domain | [Alpha-Fleet](2026-07-18-alpha-fleet.md) · [Research log](../research-log.md) |

## Further reading

- **On this site:** [Data warehouse status](../deep/data-warehouse.md) · [Work in flight](../work-in-flight.md)
