# AGENTS.md

Cross-tool agent instructions for this repo (the [AGENTS.md](https://agents.md/) convention).
**The canonical, complete instructions live in [`CLAUDE.md`](CLAUDE.md).**

## Bootstrap

Tools that load only `AGENTS.md` must read `CLAUDE.md` before changing this repository.
Do not define independent policy here: Cursor loads both files automatically, while Claude Code
loads `CLAUDE.md`, so duplicated rules would waste context and eventually drift.

Terminology (stack vs layer, family naming) is canonical in `CONTEXT.md`.
Agent operating manual: `docs/for-agents.md`. Architecture: `CLAUDE.md`.

Cursor-scoped rules (do not duplicate CLAUDE): `.cursor/rules/*.mdc`.

## Agent handoff / scratch files

Do **not** commit handoff/status notes (`READY.md`, `NO_CI.md`, `HANDOFF.md`, `SCRATCH.md`, …) at
the repo root — the v0.4 review wave saw the fleet commit these repeatedly, and every gatekeeper
had to delete them by hand (qs-cdk7). These filenames are now `.gitignore`d at root so a stray one
won't land in a diff, but the right fix is to not write it there in the first place: put session
scratch/handoff notes in your session scratch dir (e.g. `.claude/worktrees/<name>/`, or whatever
local staging area your tool gives you), or say it in the PR description — never as a tracked
repo-root file.

## Model routing (Cursor Auto/Composer vs Claude Code)

When Claude / frontier quota is exhausted, keep shipping **maintenance** on Cursor **Auto** or
**Composer**. Escalate design and research gates to Claude Code when quota returns.

| Prefer Auto / Composer (weak) | Prefer Claude Code / frontier |
| --- | --- |
| Mirror tests, coverage gaps | New alpha / overlay / book logic |
| ruff / mypy cleanup on scoped paths | `run_experiment` / ledger / promote |
| Docs typos, link hygiene | Data contract (raw/bars/panel) changes |
| Dead code flagged by ruff | Architecture / deep-module refactors |
| Agent-friendly tidy (names, small splits) | beads PRD / ticket design |

**Session protocol for weak models:** load skill `weak-model-maintenance`, state allowed/forbidden
files up front, one task class per chat, finish with a handoff block (`handoff` skill).

## Project skills

| Skill | When |
| --- | --- |
| `weak-model-maintenance` | Quota-low maintenance; Auto/Composer sessions |
| `mirror-adapter-test` | New tests by copying an existing `tests/` peer |
| `coverage-gap` | Focused pytest-cov holes (not 100% repo-wide) |
| `resolve-ticket` | Full beads ticket → PR pipeline (strong model) |
| `consume-review` | Pull Bugbot / human / CI review into an inbox and fix item by item (Claude Code only; not symlinked into `.cursor/skills/`) |

Personal skills already expected on this machine (mattpocock + helpers): `tdd`,
`improve-codebase-architecture`, `handoff`, `codebase-design`, plus `pytest-coverage` and
`code-review-and-quality`. Inside this repo, **`coverage-gap` overrides** the global
`pytest-coverage` "chase 100%" goal.

## Acceptance defaults

```bash
uv run pytest tests/<module> -q          # prefer scoped package dirs — see tests/README.md
uv run pytest <paths> -q
uv run ruff check <paths>
uv run ruff format --check <paths>
uv run mypy src   # if src changed
```

Resolve old flat names via `tests/LAYOUT.tsv` or `find tests -name 'test_<name>.py'`.

## Cursor Cloud specific instructions

The update script installs `uv`, runs `uv sync` with the canonical agent extras
(`dev backtest scheduler nautilus web docs`, same set as `scripts/cloud-bootstrap.sh`), sets
`core.hooksPath .githooks`, and runs `npm ci` in `frontend/`. `uv` lands in `~/.local/bin`
and `~/.bashrc` already sources `~/.local/bin/env`, so login shells get `uv` automatically;
one-off/non-login shells may need `export PATH="$HOME/.local/bin:$PATH"` first.

Standard lint/test/build/run commands are in `CLAUDE.md` and `README.md` — don't duplicate
them. Non-obvious caveats worth remembering:

- **Web research desk = two dev processes.** Backend `uv run uvicorn quant.web.app:app --port 8000`;
  frontend `cd frontend && npm run dev` (`:5173`, proxies `/api` → `:8000`). The backend also
  serves the built `frontend/dist` SPA directly on `:8000`, so `npm run build` + backend alone
  is a single-process alternative to the Vite dev server.
- **Most report pages work with zero data provisioning.** `/api/reports/*` (scoreboard,
  factor-catalog, changelog, macro, findings) read the committed research ledger, so those pages
  render real data out of the box.
- **Data + ensemble pages need a baseline cache.** `/api/data/*` (Data Workbench, candlestick
  charts, market backtest) **and** `/api/reports/ensemble` (the signal-ensemble optimizer) read
  *committed baseline bars* that require `EODHD_API_KEY` to provision `.baseline_cache/`. Without
  it, `/api/reports/ensemble` returns HTTP 500 (`FileNotFoundError: No committed us.stock bars
  under .baseline_cache/us/stock`, surfaced in the UI as a "request failed — is the backend up?"
  toast) and the data pages render blank (the UI backtest button reports "backtest request failed
  — does the symbol have a committed route?"; the console's UI strings are in Chinese). This is a
  data gap, not an app bug.
- **CLI bars ≠ web bars.** `quant ingest` writes to the local DuckDB store (`quant backtest`/`show`
  read it); the web `/api/data` datasets are a separate committed-bars path.
- **Crypto ingest exchange gotcha (off-fornax).** `us.stock`/`fx`/`crypto` default to `RawSource`
  which raises `RawUnavailableError` off the fornax host. For a live smoke test use ccxt with
  `--exchange coinbase` (works); `binance` is geo-blocked (HTTP 451), `okx` hits a ccxt keysort bug,
  and `kraken` returns 0 daily rows.
- **Expected pytest skips.** ~14 skips are normal here (`alphas`/`ml`/`opt` extras not installed,
  and `baseline_data` tests need `EODHD_API_KEY`).
