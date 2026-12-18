# ADR-0012 · Engineering claims must carry an executable falsification probe

- **Status**: Proposed (2026-08-01)
- **Background tickets**: qs-qi6c / qs-eqnr / qs-ge8a (retracted) / qs-g8ml

## Situation

The v0.8 architecture review on 2026-08-01 ran four parallel exploration fronts plus measurement
on the fornax data plane, and produced a large number of defect claims with file:line. I tallied
the 8 of them on which a **falsification check was actually run**:

| Claim | Result |
|---|---|
| The A-share universe has survivorship bias | **Falsified**: using `max(date)` to measure an archive **filled by the full calendar** measures the fill policy |
| `is_st` future dates cause look-ahead | **Falsified**: the consumer's `reindex(index)` already clips to the caller's dates |
| `oi_slope` should be excluded from `sr_std` | **Falsified by a counter-example**: it would flip tranche4 from REJECT to PASS, i.e. launder the trial count |
| `core` transitively depends on `data` | **Overstated**: the lazy import is inside a function body, with no startup-time coupling |
| The IB arming gate is bypassed | **Holds, severity needs correction**: a latent fail-open, not a live trading path at the time |
| Yahoo unadjusted / fill_log crash / stalled updates / inconsistent column names | Hold |

**Of 8, 3 were falsified and 2 corrected: 62% needed changing.**

The point is that **every falsified claim was one cheap falsification check away**. D1 only needed
"take a known delisted stock and look at what its rows look like"; `is_st` only needed "read
whether the consumer clips". The failure mode is not judgment but **reporting before running that
step**.

And without long-term memory this failure **recurs**: the same "defect" is rediscovered and
re-ticketed, even though it was already resolved or ruled on elsewhere.

## Decision

**An engineering claim without an executable probe is a hypothesis, not a finding.**

A "probe" = a small piece of code that **exits non-zero when the defect exists and exits zero
once it is fixed**. Four constraints:

1. **Probes before claims.** If you cannot write a probe that turns red, you have not proven the
   defect exists, and you may not file a ticket.
2. **A probe must have a positive control.** A case that **must** fire. Without it the probe may
   be measuring something else: D1's probe on a filled archive always returns "no dead names", and
   was never capable of answering correctly.
3. **The probe stays in the repo and does not vanish when the ticket closes.** Fixing = making the
   probe green; afterwards it permanently guards against regression in CI.
4. **A probe must not still be red when a ticket is closed** (qs-1kwa, added 2026-08-30). The
   first three only guard the direction of **opening** a ticket, while the other leg of the loop
   **does not ring by itself**: a strict xfail *passes* while the defect is still present, so
   "ticket closed + probe still XFAIL" is one quiet green line in CI. `qs-zadr` was closed on the
   strength of a commit sitting on an unmerged branch, and sat there for 7 days unnoticed;
   measurement found 8 more of the same shape. The criterion is **static**, and that is exactly
   why it works: the very existence of the `xfail(strict=True)` marker is the evidence, since if
   the defect were fixed, XPASS would already have forced the marker to be removed.
   A red that is left deliberately **must be declared by name**: `reason="STANDING-RED qs-xxxx:
   ..."`. Without this exit, the gate would also condemn designed-in forcing functions and become
   a detector that "judges everything wrong", which is exactly the failure mode that rule 2 is
   meant to prevent.

## Why not "write more documentation"

**This round already proved that prose documentation becomes a liability.** `ib_node.py:9-12`
asserts that IB goes through the arming gate; that is false, and it is more dangerous than no
documentation, because it makes readers **stop checking**. The resident reconciliation described
at `positions.py:19-24` has zero production callers. Documentation describes intent, **probes
describe fact**, and only the latter errors out when the facts change.

Corollary: **do not write as documentation an assertion that can be written as a probe.**
Documentation is for "why", and probes carry "is it so".

## Prototypes already in the repo (this is not a new invention, it is a generalization)

- `tests/data/test_layer_discipline.py`: research scripts must not read vendor files directly,
  **with an allowlist that can only shrink**
- `test_legacy_allowlist_only_shrinks`: an exemption that has been fixed but left in place reports
  itself
- `unpromoted_charges` / `pod_verdicts_without_ledger` (qs-rl86 / qs-pfpf): executable assertions
  of charging loopholes
- `tests/architecture/test_import_linter_contract.py`

These **already are** executable engineering claims. What the ADR does is raise this from
"individual good practice" to "a precondition for filing a ticket".

## Three companion items (other faces of the same decision)

### 1 · Data contracts must declare "the semantics that make a naive query wrong"

The root cause of D1 was that the archive is **filled by the full calendar and is NaN after
delisting**, and nowhere was this declared. `config/data_contracts/` has 44 YAML files, but
`validate_contract` is **not on the read path** (only one research script calls it): the contract
exists but does not constrain.

A contract should declare not only the schema but the **fill policy, missing-value semantics, and
what "the last row" means**. Had the contract originally said "the price panel is filled by
calendar; liveness = the last bar with `paused==0`", D1 would have been done right the first
time.

### 2 · ADRs must be readable by reviews

An architecture review currently **cannot know that some ground has already been ruled on**. ADRs
gain a `covers:` field (a list of modules/paths), the review tooling reads it, and candidates
that fall on already-ruled ground are explicitly flagged: either with an argument for "why this
ADR should be reopened", or not raised. This is the mechanization of "a conflict with an ADR must
be explicitly flagged" in the `improve-codebase-architecture` skill.

### 3 · Agent orchestration: have agents hand in probes, not prose

The four Explore agents this round had excellent **breadth**, but what they delivered were
**claims**, and all the verification fell on me, **serial and expensive**. The fix:

- **An agent's deliverable is a runnable falsification script for each finding**, not paragraphs.
  Verification then becomes "just run it", parallel and cheap;
- **Make adversarial verification mandatory**: the in-repo playbook already requires, for research
  claims, "dispatch N testers holding the opposing position". The same applies to engineering
  claims; doing it by hand this round gave a 62% correction rate, and that number is itself the
  reason it must be enforced;
- **Search must also be charged**: the 5th review of the same subsystem should be visible.
  Otherwise the same batch of tickets is repeatedly rediscovered and refiled, which is exactly
  isomorphic to what `family_history` does for research directions.

## Consequences

**Cost**: filing an architecture ticket becomes more expensive (a probe that turns red must be
written first). This is **intentional**: a 62% correction rate says most cheap tickets are wrong,
and the downstream cost of a wrong ticket is far higher than writing a probe.

**Benefits**:
- Claims are re-runnable, so nothing is taken for granted even without long-term memory;
- Fixes have an objective completion criterion, so "fixed" is no longer self-reported;
- Probes stay in the repo, so the same defect cannot quietly regress or be rediscovered twice;
- Retraction is first-class: when D1 was retracted, what was left behind was "why that
  measurement method was wrong", not just a closed ticket.

**Not doing**: we do not pursue 100% coverage. Probes target **claimed** defects, not every line
of code. A gate that is always lit for all work in progress is no gate (this lesson was already
paid for in the allowlist design of qs-pfpf).
