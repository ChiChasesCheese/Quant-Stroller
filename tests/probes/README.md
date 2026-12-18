# tests/probes — the executable form of a defect claim

> **A defect claim with no executable probe is a hypothesis, not a finding.** (ADR-0012)

The basis is measurement: of the 8 claims in one architecture review, **3 were falsified and 2 were
corrected**. Every falsified claim was one cheap falsification check away from being caught; the
failure mode is not judgment, it is **reporting before running that one step**.

## How to write a probe

The file is named `test_<ticket-id, non-identifier characters replaced by underscores>.py`
(`qs-e1nu.19` → `test_qs_e1nu_19.py`; see pitfall one below for why). It needs **both** of these:

```python
import pytest

@pytest.mark.xfail(strict=True, reason="qs-xxxx: one sentence stating the defect")
def test_<assertion_that_the_defect_is_gone>() -> None:
    ...          # defect still there -> red -> xfail absorbs it; defect fixed -> green -> XPASS -> CI red, forcing you to wrap up

def test_<the_detection_logic_really_fires>_positive_control() -> None:
    ...          # construct a case that **must** trigger
```

## Why strict xfail

It makes three things hold at once, without anyone needing to remember to do them:

| Moment | Behavior |
|---|---|
| Ticket filed | probe red → xfail absorbs → CI green, but the **claim is recorded and re-runnable** |
| Fixed | probe green → **XPASS → CI red** → forces you back to remove the marker and close the ticket |
| Fabricated defect | XPASS immediately → if you cannot write a red probe you cannot prove the defect exists |

**The probe is therefore at once the claim, the acceptance criterion, and a permanent regression guard.**

## The positive control is not formalism

qs-ge8a (withdrawn) tested survivorship bias with `max(date)`, but the archive is **filled over the
full calendar**, so that probe **never had the ability to answer correctly**, yet it looked perfectly
normal. The positive control asks one question: **given a known defect, does it fire?**

## Two pitfalls we hit (qs-e1nu.22, from measurements on qs-e1nu.19)

Both are holes in **the gate itself**. What they share: the gate looks green while the thing it
guards is no longer there.

### Pitfall one · the filename is the module name

pytest's default import mode takes the basename to `import_module`, and **a dot in a module name is
a package separator**: `test_qs_e1nu.19` is read as "module `19` under package `test_qs_e1nu`", and
measurement gives `ModuleNotFoundError`. `probe_path` now normalizes **every** non-identifier
character to `_` (previously it normalized only `-`). Just do the same when writing probes: sub-ticket
ids with dots (`qs-xxxx.n`) are normal in bd.

### Pitfall two · a `Skipped` escape silently mutes the probe

**A `strict=True` xfail rules on only two outcomes: red (absorbed) and green (XPASS, forcing you to
wrap up). `skipped` is the one outcome it does not handle.** A probe that turns itself into a skip is
a quiet green line on CI forever, indistinguishable from "checked, no problem": exactly the qs-ge8a
"detector that never had the ability to answer correctly" in a new outfit.

And `Skipped` inherits from **`BaseException`, not `Exception`**, so `pytest.raises(SomeError)`
**cannot catch it**. This was the shape in the qs-e1nu.19 probe body: the fixture under test
translates "no key" into a skip, which passed through `pytest.raises` and escaped the probe. The
correct form is to **translate it into a failure on the spot**
(`tests/probes/test_qs_e1nu_19.py:141-148`):

```python
try:
    with pytest.raises(RawUnavailableError):
        _fixture_body()()
except pytest.skip.Exception as exc:          # name the exception to catch; never bare-catch BaseException
    pytest.fail(f"a non-auth failure was swallowed into a skip: {exc}")
```

Two machine gates now back this up, **with a deliberate division of labor**:

| Gate | Where | What it catches | What it cannot catch |
|---|---|---|---|
| AST shape | `quant.probes.probe_shape` → gap kind `silent-skip` | shapes the probe file **can itself write**: `except BaseException` / bare `except`, `pytest.skip()` / `importorskip()` (especially at module level), `mark.skip(if)` pressed on the claim | a `Skipped` raised by production code |
| Outcome guard | `tests/probes/conftest.py` | any probe that reports itself as `skipped` (except the xfail kind) | files that blow up at collection time |

**Shapes that can be written in the file belong to the AST; what is only known by running belongs to
the outcome guard.** The outcome guard deliberately has **no** exemption switch: a "this one may
skip" marker would immediately become the hiding place for the next mute probe. If the environment
really cannot supply it, that means the claim is not yet executable evidence: switch to injection /
mocks, and do not swap in a quiet green line on CI.

## Boundaries

- **Only `bug` tickets are gated.** A task/feature says "there should be X", not "X is broken";
  demanding probes for them would keep this gate lit for all work under construction, and a gate
  that is always lit is no gate.
- **Refactors are not covered.** The executable form of "behavior unchanged" is a characterization
  test, which has a different shape, and you cannot reliably tell from a diff whether a change is a
  refactor.
- The backlog goes through `quant.probes.LEGACY_UNPROBED_BUGS`, which **can only get shorter**: a
  ticket that already has a probe but is still on the allowlist is reported by the gate itself.

## After fixing one

1. The probe **XPASS** ⇒ CI red (the intent of strict xfail);
2. Remove the `xfail` marker so it becomes a **permanent regression guard** (probes are not deleted
   when the ticket closes);
3. `bd close <ticket-id>`;
4. **Refresh the ticket mirror in the same PR**: `bash scripts/refresh_ticket_mirror.sh`.

Step 4 is not optional. The local gate reads live `bd`, **CI reads the committed mirror**: doing
only the first three steps makes CI report `no-claim`: the ticket is still open in the mirror while
the probe no longer asserts any claim. This ordering was hit for real on qs-q3dn.

## Running

```bash
uv run python -m quant.probes          # exit code 1 = a defect claim has no probe (or the probe has the wrong shape)
uv run pytest tests/architecture/test_every_bug_claim_has_a_probe.py   # the gate's own positive and negative cases
uv run pytest tests/probes             # the outcome guard takes effect here
```

## The reverse direction: ticket closed, probe still red (qs-1kwa)

Everything above on this page is about the **open-ticket** direction. The loop has another leg, and
it **does not fire on its own**: `xfail(strict=True)` **passes** while the defect is still there, so
"ticket closed + probe still XFAIL" is a quiet green line on CI. `qs-zadr` was closed on the strength
of a commit sitting on an unmerged branch, and that contradiction lay there for 7 days.

`quant.probes` now gates both directions:

| Direction | Criterion | gap kind |
|---|---|---|
| Filing a ticket | an open bug ticket must have a correctly shaped probe | `missing` / `no-claim` / `no-control` / `silent-skip` |
| Closing a ticket | for a closed bug ticket, the probe may not still carry `xfail(strict=True)` | `closed-still-red` |

**The wrap-up order is therefore constrained**, with the two gates clamping it from both sides:
remove the marker first and then close the ticket, and `no-claim` goes red (the probe asserts
nothing while the ticket is still open); close the ticket first and then remove the marker, and
`closed-still-red` goes red. The correct approach is to **do it all in one push**: fixed ⇒ XPASS ⇒
remove the `xfail` marker ⇒ close the ticket ⇒ `scripts/refresh_ticket_mirror.sh` to refresh the
mirror (CI reads the mirror, local reads live `bd`).

### Red left on purpose must be **declared by name**

Some red is a forcing function by design (e.g. a claim kept as the mandatory wrap-up of a migration).
That is allowed, but it must be written out:

```python
@pytest.mark.xfail(strict=True, reason="STANDING-RED qs-xxxx: kept as the mandatory wrap-up of the pod migration")
```

Writing it in a comment does not count: the criterion reads only the `reason` argument. "On purpose"
thereby becomes an auditable declaration findable with `rg "STANDING-RED" tests/probes`, rather than
something people have to remember.

The backlog (on the day of the inventory, 9 closed tickets still had red probes) is in
`quant.probes.LEGACY_CLOSED_STILL_RED`, each entry carrying a one-line classification written after
reading each ticket's closing reason, and it **can only get shorter**. The correct way to clear one is
one of two: fix the defect, or reopen the ticket. **Relabeling a falsely-closed ticket `STANDING-RED`
to clear the red is not allowed.**
