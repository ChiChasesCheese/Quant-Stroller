# .githooks: the local gates, and why they can silently not apply

## Layout

```
.githooks/
├── pre-commit      dispatcher (shim): only decides which worktree the hook body is read from
├── pre-push        same
├── hooks.d/
│   ├── pre-commit  the real hook body: ruff / mypy / mkdocs --strict
│   └── pre-push    the real hook body: docsgov / quant.probes / resolve_market_configs
└── doctor.sh       `sh .githooks/doctor.sh` -- health check for this chain
```

## Install (once per clone)

```sh
git config core.hooksPath .githooks     # note: a **relative value**
```

**The relative value is a criterion, not a style choice.** Measured (qs-indz):

| `core.hooksPath` | whose hooks run in a worktree |
| --- | --- |
| `.githooks` (relative) | **this worktree's own** ✔ |
| `/abs/path/.githooks` (absolute) | the copy at whatever commit that checkout **currently sits on** ✘ |

`core.hooksPath` is **repo-level** config, shared by all worktrees. Stored as an absolute path,
it records the worktree path of **one particular checkout**, and the primary checkout is rarely
on main (it is the working copy a human uses). Net effect: **ADR-0012's earliest interception
point was dead for every worktree worker.** Measured in qs-indz: the primary checkout's pre-push
was 52 lines (docsgov + resolve), main's was 59 lines (docsgov + **probes** + resolve), and the
probes gate never ran.

The cost was measured: the supervisor filed qs-zn6a (a P1 bug) without writing a probe, and
**pushed it with a fully green local pre-push**; qs-e1nu.34/.35 were the same, with the red
appearing only in CI and consequently blocking five concurrent PRs. fornax's self-hosted runners
number only 4 and often queue. A gate's value is in sounding **early**.

## The dispatcher is a backstop for "we cannot change the config on someone else's machine"

The repo side cannot change an operator's `git config`, so `pre-commit` / `pre-push` are built as
**bootstrap dispatchers**: they ask `git rev-parse --show-toplevel` which worktree this operation
happens in, then exec that tree's `hooks.d/<hook>`. **The hook follows the code being pushed, not
any particular checkout.**

It rescues the absolute-path case (provided that checkout already has the dispatcher). It cannot
rescue the case below.

## The case it cannot rescue: a **copy**

A third-party integration may **copy** `.githooks/*` elsewhere and point `core.hooksPath` there.
Measured: `bd hooks install` does exactly this. `.beads/hooks/pre-commit` is a byte-for-byte
copy of `.githooks/pre-commit` plus a block of beads' own, and `core.hooksPath` points at
`.beads/hooks`.

That is a **snapshot from install time**: it is blind to any later evolution of `.githooks/`
(including the ADR-0012 probe gate added afterwards), yet looks exactly like "configured". The
dispatcher cannot rescue it, because git never reads `.githooks` at all.

**So run a health check periodically**:

```sh
sh .githooks/doctor.sh
```

It answers, item by item: whether hooksPath is relative or absolute, whether each hook file is
executable (git **silently skips** a non-executable one), and whether it is a dispatcher or a
copy. A non-zero exit code means your local gates are not guarding what you think they guard.
