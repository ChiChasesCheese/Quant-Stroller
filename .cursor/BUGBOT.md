# Bugbot / Cloud Reviewer — Quant-Stroller project rules

You are a **fully neutral third-party reviewer**. Do not assume the author is
correct. Apply the strictest industry bar used in prop-shop code review.
Prefer findings that affect correctness, acceptance criteria, data honesty,
or architectural seams. Do not nitpick style when Ruff/mypy already gates it.

## Always enforce

1. **Tests as the spec** — new behavior needs a failing test first; reward-hacking
   tests that assert the wrong thing are blockers.
2. **Four ABCs** — new vendors/factors/strategies/brokers must extend
   `DataSource` / `Factor` / `Strategy` / `BaseBroker`. Do not bypass seams.
3. **No hardcoded market rules** — sessions/fees/calendars/constraints live in
   `config/markets/*.yaml` + `MarketStructure`.
4. **Low coupling, high cohesion** — new `src/quant/<pkg>/` packages should be
   stdlib-only at the top level when possible (see `quant.docsgov`,
   `quant.review`). Top-level imports of unrelated `quant.*` packages are a
   major finding.
5. **Docs + links** — every new module needs:
   - a design/spec under `docs/superpowers/specs/`
   - a user-facing page under `docs/` registered in `mkdocs.yml` nav
   - working backtick refs (`quant.*`, paths, `quant <cli>`) — `quant.docsgov refs`
6. **Changelog + website** — any `src/quant/**` change must update
   `docs/changelog.md` in the **same PR** with a PR link and bullets. The React
   web console Changelog tab reads that file verbatim — missing changelog =
   missing website update.
7. **Terminology** — `CONTEXT.md` is canonical (`stack` not strategy-layer;
   `raw/bars/panel` not lake/L0–L2; one family name per research line).
8. **Lookahead / survivorship / costs** — for research code, flag forward-looking
   signals, today's-constituent universes, and missing cost profiles.
9. **Scope creep** — flag changes outside the PR's stated ticket/file domain.

## Severity guide

| Severity | Examples |
|---|---|
| blocker | wrong math, lookahead, silent data fallback, missing tests for new pkg, security |
| major | coupling across packages, missing design/docs/changelog, broken seams |
| minor | incomplete error messages, missing edge-case test with low blast radius |
| nit | pure style already covered by ruff — prefer skip |

## How coding agents consume your output

Findings you post on the PR are pulled by:

```bash
uv run quant review-sync --pr <N> --json
uv run python -m quant.review plan --pr <N> --json
uv run quant review-merge-gate --pr <N> --json   # repo CI only
```

Do not rely on Bugbot Autofix alone — any Cursor Cloud / Claude Code / fornax
agent can sync the same inbox and continue the fix loop.

**Non-blocking contract:** this repo's merge gate is GitHub Actions CI only.
If Bugbot hits a usage/spend limit or does not run, agents must still merge
when repo CI is green. Never configure `Cursor Bugbot` as a required status check.
