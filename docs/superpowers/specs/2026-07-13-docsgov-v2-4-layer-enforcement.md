# Docsgov v2: 4-Layer CI Enforcement

> Problem: docs silently go stale. Agent self-discipline doesn't scale. Need machine-enforced gates that block merges when docs drift from code.

## Current State

`src/quant/docsgov/` has 3 working checkers + 1 advisory:

| Checker | What | Status |
|---|---|---|
| `refs` | Backtick refs resolve to real files/modules/CLI | Working, comprehensive |
| `ideas` | Every ledger family has a docs page | Working, 88/93 grandfathered `null` |
| `freshness` | Current-state pages reviewed within window | Working, only 6 pages tracked |
| `narrative` | Changelog/research-log touched on code change | Advisory, can be ignored |

**Gaps that v2 must close:**

1. No page knows who owns it → stale pages rot无人认领
2. Freshness registry too small → most docs escape review
3. No code-change → doc-change impact rules → PRs land with stale docs
4. No unified health score → can't see debt at a glance
5. No anchor/image link checking → broken internal links silently survive
6. No schema validation of `docsgov.json` → typos produce false passes

## Design: 4 Layers

### Layer 1: Inventory (what exists)

**Goal:** Every doc page is cataloged with metadata. Machine-readable.

**Add to `config/docsgov.json`:**

```json
{
  "inventory": {
    "pages": {
      "docs/concepts/why-backtests-lie.md": {
        "owner": "research",
        "type": "concept",
        "review_window_days": 60,
        "freshness": "2026-07-13"
      }
    }
  }
}
```

**Fields:**

| Field | Required | Description |
|---|---|---|
| `owner` | yes | Team/role responsible: `research`, `infra`, `data`, `web` |
| `type` | yes | `concept` / `reference` / `deep` / `guide` / `idea` / `adr` / `diary` |
| `review_window_days` | no | Overrides default per-type window |
| `freshness` | no | Last verified date (auto-set by `touch`) |

**Defaults by type (if no per-page override):**

| Type | Window | Rationale |
|---|---|---|
| `concept` | 60d | Core mental models, change slowly |
| `reference` | 45d | API/capabilities, change with code |
| `deep` | 90d | Deep dives, rarely change |
| `guide` | 60d | How-to, change with workflow |
| `idea` | 365d | Historical record, rarely update |
| `adr` | ∞ | Decision records, never update |
| `diary` | ∞ | Historical, never update |

**CLI addition:** `python -m quant.docsgov inventory` — scans `docs/**/*.md`, reports unregistered pages, outputs JSON for CI.

### Layer 2: Ownership (who's responsible)

**Goal:** Every page has an owner. Stale pages → owner gets flagged.

**Enforcement:**

- `inventory` checker fails if any non-exempt page lacks an `owner`
- `freshness` checker includes owner in output: `FRESHNESS-WARN docs/foo.md (owner: research) — 52d old, window 45d`
- CI comment on PR lists stale pages with owners

**Exempt from ownership:** `docs/diary/`, `docs/adr/`, `docs/changelog.md`, `docs/superpowers/`

### Layer 3: Freshness (automated staleness)

**Goal:** Stale pages block merges. Auto-touch on review.

**Changes from v1:**

1. **Expand registry:** Every non-exempt page in `inventory` is automatically a freshness candidate. No manual registration needed.
2. **Per-type defaults:** See Layer 1 table. Override per-page when needed.
3. **Auto-touch on merge:** When a PR merges and touches a freshness-tracked page, auto-update `freshness` date. Implementation: `narrative.py` already runs `git diff`; add `touch` call for changed pages.
4. **Severity levels:**

| Age | Severity | CI behavior |
|---|---|---|
| ≤ window | clean | Pass |
| window < age ≤ 2×window | `freshness-warn` | Print, no block |
| > 2×window | `freshness-fail` | **Block merge** |

5. **`touch` subcommand gains `--all-reviewed`** flag: marks all registered pages as reviewed today (for batch review sessions).

### Layer 4: Impact (code change → doc change)

**Goal:** When code changes, affected docs are flagged. If affected docs aren't touched in the same PR, CI warns/blocks.

**Mechanism:**

Add `config/docsgov-impact.json`:

```json
{
  "rules": [
    {
      "pattern": "src/quant/data/health.py",
      "docs": ["docs/concepts/why-backtests-lie.md", "docs/deep/data-governance.md"],
      "severity": "warn"
    },
    {
      "pattern": "src/quant/experiment/gates.py",
      "docs": ["docs/concepts/multiple-testing.md", "docs/reference/experiment-framework.md"],
      "severity": "fail"
    },
    {
      "pattern": "src/quant/portfolio/allocation.py",
      "docs": ["docs/concepts/risk-parity-and-all-weather.md"],
      "severity": "warn"
    },
    {
      "pattern": "src/quant/data/sentiment/",
      "docs": ["docs/concepts/market-sentiment-factors.md"],
      "severity": "warn"
    }
  ]
}
```

**Fields:**

| Field | Description |
|---|---|
| `pattern` | Glob matching changed file paths |
| `docs` | List of doc pages that should be reviewed when pattern matches |
| `severity` | `warn` (print reminder) or `fail` (block if docs not in PR diff) |

**CLI:** `python -m quant.docsgov impact --base <ref>` — runs `git diff`, matches changed files against rules, checks if affected docs are in the diff. Outputs:

```
IMPACT-WARN src/quant/data/health.py changed → docs/concepts/why-backtests-lie.md not in this PR
IMPACT-FAIL src/quant/experiment/gates.py changed → docs/concepts/multiple-testing.md not in this PR
```

**Bootstrap:** Start with ~10 rules covering the most critical code→doc mappings. Grow over time.

## Implementation Plan

### Phase 1: Inventory + Ownership ✅

- [x] Add `inventory` section to `config/docsgov.json`
- [x] Add `type` and `owner` to every non-exempt page (86 pages)
- [x] Implement `inventory` checker in `src/quant/docsgov/inventory.py`
- [x] `freshness` reads from inventory (not separate registry)
- [x] CI: `inventory` checker fails on unregistered pages

### Phase 2: Impact Rules ✅

- [x] Create `config/docsgov-impact.json` with 15 rules
- [x] Implement `impact` checker in `src/quant/docsgov/impact.py`
- [x] CI: `impact` checker warns/fails on code→doc drift

### Phase 3: Auto-touch + Polish ✅

- [x] Auto-touch pages on merge (`auto-touch` subcommand)
- [x] `touch --all-reviewed` flag
- [x] `--json` output mode for CI parsing
- [ ] Anchor link checking in `refs.py` (deferred — low priority)
- [ ] Image/media reference checking in `refs.py` (deferred — low priority)

## CI Integration

Current: `uv run python -m quant.docsgov all` in CI.

After v2: same command, now runs all 5 checkers:

```
refs → ideas → freshness → inventory → impact
```

Exit code 1 on any `fail`. Warnings printed but don't block.

## Anti-Patterns

- **Don't track every page manually.** Inventory auto-discovers pages; ownership is metadata.
- **Don't use freshness as a code review tool.** It's for staleness, not quality.
- **Don't add impact rules for every file.** Only for files whose docs *must* stay in sync.
- **Don't block on `narrative`.** It's advisory — changelog/research-log are human judgment.
