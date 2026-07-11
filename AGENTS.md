# AGENTS.md

Cross-tool agent instructions for this repo (the [AGENTS.md](https://agents.md/) convention).
**The canonical, complete instructions live in [`CLAUDE.md`](CLAUDE.md)** — read that first;
this file is the tool-agnostic pointer plus the five rules you must never break.

## Non-negotiables

1. **Data via `load_bars`** (cache-first); cross-sectional equity research uses the PIT
   universe (`sp500_close_panel`) — never today's index list on history.
2. **Rigorous experiments go through `run_experiment`** (purged-CV / deflated-Sharpe /
   data-quality / lookahead gates + ledger). No ad-hoc harnesses.
3. **Honest verdicts.** A clean REJECT beats a forced PASS. Never cherry-pick windows,
   params, or names.
4. **Docs discipline is machine-enforced** (`uv run python -m quant.docsgov all`, runs in CI):
   every backtick reference in docs must exist; every new ledger family needs a
   `docs/ideas/` explainer registered in `config/docsgov.json`; current-state pages have
   review windows. See `docs/for-agents.md`.
5. **Green gate before you finish**: `uv run pytest -q && uv run ruff check . &&
   uv run ruff format . && uv run mypy src` — the repo is at 0 errors; keep it there.

## Commands

```bash
uv sync --extra dev --extra backtest --extra app --extra nautilus   # setup
uv run pytest                                                       # ~1500 tests
uv run quant --help                                                 # CLI surface
```

Terminology (stack vs layer, family naming) is canonical in `CONTEXT.md`.
Agent operating manual: `docs/for-agents.md`. Architecture: `CLAUDE.md`.
