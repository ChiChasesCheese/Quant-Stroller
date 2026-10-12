# qs-zn6a / qs-63hw · scout verdict ↔ ticket reconciliation

**This is a diagnostic, not a fix and not a mutation.** It creates no ticket, closes no
ticket, edits no verdict file, and writes nothing anywhere. It reports drift. Every finding
below is reproducible by running the script.

```bash
uv run python -m research.scout_labs.verdict_recon.verdict_ticket_recon          # text
uv run python -m research.scout_labs.verdict_recon.verdict_ticket_recon --json   # machine
uv run python -m research.scout_labs.verdict_recon.verdict_ticket_recon --no-bd  # mirror path
```

Two lookup paths, following `mkdocs_hooks/live_research.py`: `bd list --all --json` when the
binary answers, otherwise the committed `research/backlog/tickets.jsonl` mirror. When both
are readable, the drift between them is reported too.

## Classification

| Status | Meaning |
| --- | --- |
| `LINKED` | accept → the recorded id exists in the ticket universe |
| `GHOST` | an id was recorded, but no such ticket exists (built in a lost workspace) |
| `UNRECORDED` | no id at all, or a placeholder (`PENDING-BD`) — creation failed silently |
| `RETIRED_MD` | the id is a path into `research/backlog/*.md`, a channel retired 2026-07 |
| `RECOVERED` | no valid recorded id, **but** some ticket's text cites this verdict — a recovery pass covered the work while the *record* stays broken |
| `WOULD_BE_ACCEPT` | a hold whose rationale says in as many words it should have been an accept — blocked on infrastructure, not judgement |
| `NEEDS_HUMAN` | a hold that is a real open question |
| `REJECTED` | counted only; a reject needs no ticket |

`RECOVERED` is deliberately *not* folded into `LINKED`. The 2026-08-09 recovery made 14
directions visible again, but it did not repair a single `ticket_id` field — so the gate
qs-zn6a asks for would still be red on all of them.

## Findings — run of 2026-08-30 against `origin/main` + live `bd`

```
verdicts      : 179          tickets known : 496
counts        : GHOST 3 · LINKED 1 · RECOVERED 13 · UNRECORDED 2
                NEEDS_HUMAN 4 · WOULD_BE_ACCEPT 5 · REJECTED 151
```

**Of 19 accept verdicts, exactly 1 has a working record** — and that one (`28044744f70c` →
`qs-cym`, FinanceToolkit) points at a ticket that was closed **REJECT**. So the number of
accept verdicts that trace to a live open ticket by their own record is **zero**, unchanged
since the ticket was written.

### A. Drift *since* the 2026-08-09 recovery — 5 new breaks (qs-zn6a's core claim confirmed)

The recovery treated the 121 verdicts that existed then. Five accepts recorded since have
broken the same way, exactly as qs-zn6a predicted ("下一批还会这样丢"):

| Verdict | Reviewed | P | Direction | Break |
| --- | --- | --- | --- | --- |
| `9b70ccd195d2` | 2026-08-11 | 1 | 涨跌停后同向延续:限价隐藏超额记忆效应 | GHOST → `qs-5k5d` |
| `fc562a23b117` | 2026-08-11 | 3 | 相关矩阵谱下端(最小特征值)regime 信号 | GHOST → `qs-gpc3` |
| `d00984b84700` | 2026-08-13 | 1 | regime-gated 残差 MoE 截面波动率预测 | GHOST → `qs-75xx` |
| `9ba573219fdf` | 2026-08-25 | 2 | 杠杆 ETF loop-gain → cross-asset overnight reversal | UNRECORDED (`PENDING-BD`) |
| `eb477024202a` | 2026-08-25 | 2 | KellyBoost 多资产 growth-optimal 组合构建 | UNRECORDED (`PENDING-BD`) |

Two of these are **P1**. None is visible to `bd ready`.

Note the placeholder changed: the 2026-07 failures stored `""`, the 2026-08 ones store
`"PENDING-BD"`. Someone noticed the field was empty and made it *look* filled without making
it resolvable — the failure got quieter, not rarer.

### B. qs-63hw is understated: **9 holds, not 3**

The ticket names 3 holds awaiting a human sentence. There are now 9 hold verdicts. (The
ticket's own 2026-08-16 note already caught that it was 5; it is 9 as of today.)

**Still genuinely waiting for a human decision (`NEEDS_HUMAN`) — 4:**

| Verdict | Reviewed | Direction | In qs-63hw? |
| --- | --- | --- | --- |
| `ce4604c4b1e1` | 2026-08-08 | tick 级做市 / 微观结构均值回归 — open a new strategy class? | yes (#1) |
| `2f8871a490fd` | (undated) | 1h bar 固定阈值 + 对称 TP/SL — worth one trial? | yes (#2) |
| `7107dd8a32bb` | 2026-08-01 | 三矩阵组合构造 — collision with qs-kuuy or not? | yes (#3) |
| `a59b6e5a5607` | 2026-08-27 | 0DTE SPXW VRP: LTR ranker + margin-aware sizing | **no — new** |

**Holds whose own text says they should have been accepts (`WOULD_BE_ACCEPT`) — 5:**

| Verdict | Reviewed | Direction | Converted? |
| --- | --- | --- | --- |
| `fc89a3f431c2` | 2026-08-01 | 期权报价反演风险中性密度 | yes → qs-pm7d |
| `637b5363cd93` | 2026-08-01 | Shadow-Before-Swap 配对 NLL 门控 | yes → qs-3c2x |
| `c39a212ad9c2` | 2026-08-19 | news-event-tag drift/reversal (intended accept p3/data) | **no** |
| `93a9ceece92c` | 2026-08-21 | S&P500 相关结构 turning rate(主角度) | **no** |
| `b733727f02e7` | 2026-08-28 | 跨 regime 贝叶斯优化 XGBoost+TabNet ensemble(intended **ACCEPT P1**) | **no** |

So **3 would-be accepts (one of them P1, two days old) and 1 new genuine hold** are sitting
outside both `bd ready` and qs-63hw's scope.

### C. A fourth failure mode nobody has filed: **tickets closed against an unmerged branch**

This one is not in qs-zn6a's two-defect list and is arguably worse than either, because the
record reads as *success*.

`bd` shows these closed on 2026-07-18/19 with close_reasons asserting concrete deliverables:

| Ticket | close_reason claims |
| --- | --- |
| `qs-bc9` | `rmt_denoise_cov` + `FactorModel.fit(rmt_denoise=)` opt-in; synthetic spiked hermetic |
| `qs-qst` | circular block-bootstrap Sharpe CI (pure numpy) + `note_vs_closed_form_dsr`; 7 hermetic tests |
| `qs-9hf` | hermetic `clock_phase` TDD green (10 tests); `family=crypto_clock_phase` |
| `qs-i2c`, `qs-wkf`, `qs-16q`, `qs-54e`, `qs-8k4` | relief-gated rotation, index reconstitution, expiry-day, fill-timing, scout distill |

None of those symbols exists on `origin/main`. They exist in exactly one commit:

```bash
git log --all --oneline -S rmt_denoise_cov -- 'src/*' 'tests/*'
#   7844edcc feat(scout): fan-out pods + baseline readiness evidence (qs-i2c epic)
git merge-base --is-ancestor 7844edcc origin/main ; echo $?   # -> 1 (NOT an ancestor)
git branch -a --contains 7844edcc
#   remotes/origin/feat/scout-fanout-qs-i2c
```

Commit `7844edcc` (2026-07-18) added, among others:

```
src/quant/experiment/tsbootstrap.py            209 lines   + tests/experiment/test_tsbootstrap.py
src/quant/portfolio/covariance.py              +75 lines   + tests/portfolio/test_rmt_cov.py
src/quant/alpha/clock_phase.py                 164 lines   + tests/test_clock_phase.py
src/quant/alpha/expiry_day.py                  204 lines   + tests/test_expiry_day.py
src/quant/alpha/index_reconstitution.py        133 lines   + tests/test_index_reconstitution.py
src/quant/experiment/fill_timing.py            147 lines   + tests/experiment/test_fill_timing.py
src/quant/strategy/relief_gated_rotation.py    208 lines   + tests/strategy/test_relief_gated_rotation.py
src/quant/scout/distill.py                     162 lines   + tests/scout/test_scout_distill.py
```

Of the 39 files that commit touched, only `research/pods/podB_index_recon/eval.py` and
`research/pods/podC_relief_rotation/eval.py` are on main today (they arrived by another
route). **Eight tickets are closed; roughly 1 500 lines of implementation and eleven test
files are on a branch that was never merged.**

The direct consequence for the batch this agent was handed: **qs-i14g re-opens what qs-bc9
closed, qs-z5bn re-opens what qs-qst closed, and qs-gh3h re-opens what qs-9hf closed** — and
all three ticket pairs are correct to be open, because main genuinely has none of that code.
The scout funnel is not merely losing accept records; it is also **recording work as done
that the tree does not contain**, which is how the same idea gets scouted, accepted, built,
closed, lost, re-scouted and re-accepted.

`origin/feat/scout-fanout-qs-i2c` should be triaged before anyone builds on those tickets
again: either merge it (after re-review — it is six weeks stale) or re-open the eight
tickets. **This agent did neither; it is reported for a human decision.**

### D. Mirror drift

`research/backlog/tickets.jsonl` holds 452 rows; `bd` holds 496. **44 tickets are in `bd`
and not in the mirror; 0 the other way.** The mirror is what the docs site renders when no
`bd` host is present, so those 44 (the whole `qs-6yyk.*` shrink-campaign tree among them)
are invisible to every cloud reader. `scripts/refresh_ticket_mirror.sh` exists for exactly
this and has not been run recently.

## What the tests actually prove

`tests/scout_labs/verdict_recon/test_verdict_ticket_recon.py` — 24 tests, ~0.3s, hermetic:

* **Id extraction from the real field shape.** A slab of `bd` stdout including the
  "Install the beads plugin…" banner yields `qs-yg7c`; the `Created issue:` form wins over
  a bare scan so a title mentioning another ticket cannot shadow it; sub-ticket ids with a
  dot (`qs-e1nu.19`) parse; placeholders and retired `.md` paths yield nothing.
* **Every classification branch**, including that a `RECOVERED` verdict is *not* silently
  upgraded to `LINKED` (`is_broken_record` stays true), and that a live recorded id wins
  over a citing ticket.
* **The `WOULD_BE_ACCEPT` detector fires on all four phrasings** actually used by reviewers
  (English and Chinese), and a genuine open question stays `NEEDS_HUMAN`.
* **Unknown decisions are surfaced**, not swallowed into a bucket.
* **End to end on a fixture repo** with no `bd` at all — the cloud-build path — plus mirror
  drift reporting.
* **Read-only by construction:** the fixture tree is byte-identical before and after a full
  run. This is the property that makes the diagnostic safe to run anywhere.

No test asserts on the live repository's state: that would be red for reasons outside this
spike and would prove nothing about the code. The live numbers above are a *report*.

## The fix this does not implement

qs-zn6a's own prescription (ADR-0012: red probe first) belongs under `tests/probes/` and in
`src/quant/scout`, both outside this spike's file domain:

1. `verdict.ticket_id` must store `{"id": ..., "created_at": ...}` — an id, never stdout —
   and on failure must store the failure reason rather than `""` or `"PENDING-BD"`.
2. A probe scanning `research/ideas/verdicts/*.json` asserting every `decision == "accept"`
   resolves to a live ticket **or** carries an explicit recorded failure. Today it would be
   red on 18 of 19. It must take the same dual path this script does (`bd` when present,
   `tickets.jsonl` otherwise), or it will be a silent skip on cloud builds — the
   `tests/probes/README.md` "坑二" failure.
3. Finding C suggests a third gate that nobody has proposed: **a ticket may not be closed
   with a close_reason naming source paths that do not exist on `main`.** Cheap, and it
   would have caught all eight fanout closures on the day they happened.

`reconcile()` and `classify_verdict()` are importable, so the probe can reuse this
classifier instead of growing a second one.
