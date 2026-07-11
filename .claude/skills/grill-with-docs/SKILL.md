---
name: grill-with-docs
description: Run a doc-knowledge round (文档知识维护轮) — distill an ad-hoc conversation, chat screenshot, or brain-dump into canonical docs/ pages and research/backlog/ entries, per the process defined in CLAUDE.md. Use when the user pastes a Q&A/discussion (their own chat with another tool, a design debate, a screenshot of a conversation) and asks to "grill" it into the docs, archive the knowledge, or turn a discussion into a backlog item.
---

# /grill-with-docs

"Grill" a raw conversation for what it's actually worth: separate the knowledge
that's already **settled** (→ `docs/`) from the **candidate features/ideas**
that aren't done yet (→ `research/backlog/`), and land both on `main` the way
CLAUDE.md's 文档知识维护轮 section requires. This skill is the executable form
of that process — it does not redefine the rules, it drives them.

## 0. Input

The user hands you raw material: pasted chat text, a screenshot (or several)
of a conversation, a voice-note transcript, a half-formed idea. Read/OCR all
of it before doing anything else — don't start writing docs from a partial
read. If images are attached, use Read on every one of them.

## 1. Triage: settled knowledge vs. candidate feature

For every distinct point in the material, classify it:

- **Settled knowledge** — an explanation, a config recipe, a comparison of
  tools/approaches, a "how X works" that's true regardless of whether we ever
  build it. → goes in `docs/`.
- **Candidate next-step** — something we might implement/adopt but haven't.
  → goes in `research/backlog/` (or `research/BACKLOG_OF_BACKLOG.md` if it's
  general engineering capability rather than a specific module's debt — see
  `research/backlog/README.md` for the module→file routing table).
- **Noise** — chit-chat, dead ends, already-superseded takes. Drop it.

A single conversation often yields both: e.g. "here's how MkDocs plugin X
works" (settled) plus "we should turn this on for our docs site" (candidate,
until it's actually wired up — then it graduates to settled/changelog).

## 2. Dedup against what already exists

Before writing anything:

```bash
git fetch origin main
ls docs/concepts/ docs/deep/ docs/ideas/ 2>/dev/null
grep -ril "<topic keywords>" docs/ research/backlog/
gh_or_grep_check: grep -r "<same feature>" research/backlog/*.md
```

If the topic already has a page or backlog entry, **update it in place**
rather than creating a duplicate — CLAUDE.md is explicit that one research
direction gets one canonical name/page; aliases fragment the record.

## 3. Write settled knowledge → `docs/`

- Zero-finance-background explainers or comparisons go in `docs/concepts/`;
  deeper/technical material goes in `docs/deep/`. A concrete strategy idea
  (economic story, signal construction, what could go wrong) uses
  `docs/ideas/_template.md` as the skeleton — copy it, fill every section,
  delete the template's own instructional blockquote when done.
- **Write for a reader who knows nothing** — no unexplained jargon, link
  first-use terms to `docs/reference/glossary.md` if one is relevant.
- Ground every claim in this repo's real, tested behavior — don't restate
  generic tool docs; say what's actually true for *our* setup (versions,
  what's already wired vs. what would need enabling).
- Register the new/changed page in `mkdocs.yml`'s `nav:` (and in the
  relevant index page's reading path/table, if that section has one).

## 4. Write candidate features → `research/backlog/`

- Pick the right module file via `research/backlog/README.md`'s routing
  table (or `research/BACKLOG_OF_BACKLOG.md` for cross-cutting infra
  capability, not any one module's debt).
- Each entry: what it is, why it'd help, the data/engineering blocker if
  any, and an acceptance bar consistent with neighboring entries in that
  file (e.g. this repo's usual "OOS Sharpe ≥ 0.5 net" bar for strategy
  ideas — use the file's existing convention, don't invent a new one).
- If it's genuinely done (not just decided), don't put it in backlog —
  write it up as settled knowledge instead and, if user-visible, add a
  `docs/changelog.md` entry.

## 5. Verify

```bash
uv run --extra docs mkdocs build --strict
```

Must be clean — zero broken internal links. Reference `research/` material
by code path, not as a site-internal link (that's the existing convention;
`research/` isn't part of the mkdocs nav).

## 6. Land it — scoped exactly per CLAUDE.md's merge discipline

This is a **docs-only** change: touches only `docs/`, `research/BACKLOG.md`,
`research/backlog/**`, and (if relevant) this skill file — never `src/`.

```bash
git checkout -b <topic-branch>          # or reuse current branch if already scoped correctly
git add docs/... research/backlog/...
git commit -m "docs(<topic>): ..."
git fetch origin main && git rebase origin/main
git push -u origin <topic-branch>
# open PR
```

Per CLAUDE.md: docs-only PRs default to **rebase merge** (keeps docs history
linear) once CI/`mkdocs build --strict` is green — no need to ask before
merging your own docs-only PR, but never touch another session's PR.

**Do not** touch `.cf-deploy-trigger` — the docs site does not auto-deploy
on merge (Cloudflare build-minutes budget), and bumping that file is only
done when the user explicitly asks to publish the site, never as a reflex
after a doc-knowledge round.

## Output to the user

End with a short summary: which pages were created/updated (with paths),
which backlog file(s) got new entries, and what was deliberately dropped as
noise — not a re-print of the full content.
