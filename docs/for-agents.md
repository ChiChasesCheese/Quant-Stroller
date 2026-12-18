# Reference for AI agents

> If you are an AI agent sent to do strategy research or improvements in this repo, this page is your operating manual. Read it plus [why backtests lie](concepts/why-backtests-lie.md) and you can get started. The authoritative discipline lives in `routine.md` (the 12h batch-run SOP) and `CLAUDE.md` (architecture); this page is navigation.

## Your iron rules (violating them = the work is void)

1. **Fetch data through `load_bars`, never a bare fetch.** Cache first, fill only the gaps. The bars baseline lives in the gitignored `.baseline_cache/` (EODHD is the only source, supplied by `quant.data.provision`, basket defined in `config/baseline_universe.yaml`); macro/reference is still inherited from main (`market_data/`).
2. **Cross-sectional stock strategies must use PIT constituents** (canonical `ohlcv_panels("us.stock", …)`, fornax raw + SP500 PIT mask; off fornax, the `load_bars` route is `sp500_close_panel`). Never run history on today's list, or survivorship bias voids the work.
3. **Pass the data audit before backtesting** (`audit_bars` / `audit_universe`). FAIL-level data is unusable; paste the JSON receipt in the PR.
4. **Rigorous experiments go through `run_experiment`.** Do not write one-off harnesses that each winsorize on their own: that is gambling. The framework's gates are a mechanism, not an honor system.
5. **Accept or reject honestly.** A clean REJECT is worth more than a forced PASS. Never cherry-pick windows/parameters/instruments.

## Standard workflow

```
1. Read routine.md / CLAUDE.md; bd ready --json (open tickets, avoid duplicate work)
2. Pick a topic (top of bd ready, or scout → triage → ticket)
3. Data: load_bars (cache first) / ohlcv_panels or sp500_close_panel (PIT, debiased)
4. Write the signal function (strictly causal)
5. run_experiment(...) → runs the four gates automatically → verdict
6. Passes → open a PR + write a research note; fails → still open a PR recording the verdict + report (the death certificate goes in research/rejected/ or the pod README; REJECT is a deliverable)
7. bd close + bd dolt push; results go into the ledger ($QUANT_LEDGER)
8. **Write a dense idea explainer** (see below, a hard deliverable)
```

Heavy work (A-share data, GPU, big compute) runs on the borrowed server **fornax**, with Claude Code only local: edit locally → `git push fornax main` (the worktree checks out automatically) → `scripts/fornax 'command'` runs in the zc environment on the last 4 cards → stdout/rsync comes back. The iron rules are in the red box in the diagram (do not pollute the borrowed machine).

![fornax-remote-loop](diagrams/fornax-remote-loop.drawio)

## Hard deliverable: one dense explainer per idea (enforced by CI, not an honor system)

Whenever you use a new idea (**PASS or REJECT**), you must write an explainer for **someone who knows nothing about finance** in `docs/ideas/<idea-name>.md`, using the [`docs/ideas/_template.md`](ideas/_template.md) template. **Since 2026-07-11 this is enforced by a machine gate**: a new ledger family not registered in `ideas.pages` of `config/docsgov.json` (page + nav + index, the three together) → `uv run python -m quant.docsgov all` **goes red in CI**. The same gate also verifies that every backticked reference you write in docs (file path / `quant.` module path / CLI subcommand) really exists, so do not cite things that do not exist.

> What it is (one sentence) → background knowledge (explained from scratch, with everyday analogies, terms pointing to the [glossary](reference/glossary.md)) → why it might work / who is on the losing side → how it becomes a signal → pitfalls → **our measured results** (link the research note + ledger, write the conclusion honestly).

Then add one row each to the nav in `mkdocs.yml` and the table in `docs/ideas/index.md`, and register the family → page mapping in `ideas.pages` of `config/docsgov.json`. **Rejected ideas get written up too**: for an example see [Betting Against Beta](ideas/betting-against-beta.md) (it was rejected, but explaining "why it does not work" is just as valuable). Purpose: the doc library grows thicker with the research, both teaching people who do not know finance and serving as a reference for future agents.

## The four gates = your acceptance criteria

| Gate | What you must guarantee |
|---|---|
| `data_quality` | No residual >50% corrupt moves in the data (use the cleaned artifact) |
| `truncation_invariance` | The signal is strictly causal and does not peek at the future |
| `deflated_sharpe` | Fill in `n_trials` honestly, and Sharpe withstands multiple testing |
| `crowding` | Watch whether the family is already crowded (same family with >=5 entries in the ledger = WARN, advisory) |

The four are the core; `run_experiment` also attaches gates such as `trade_mode` (untradable directions), `scoring_coverage`, `realized_beta`, and overlay net gain (tail gain when `overlay_claim="tail"`); go by the verdict's gate report.

## Weak-lead review protocol {#weak-lead-protocol}

`REJECT(weak-lead)` is an **intermediate state**: the signal direction may be real, but it lost on magnitude / multiple testing / a known measurement bias, not on "there is no edge". It is not "almost made it", nor an open case that can hang indefinitely: a weak-lead without a review path gets picked back up weeks later as "worth another try", without the original multiple-testing debt, and that is the truly dangerous part. For the first execution see qs-a0ek (`research/scout_gate_c7_readjudicate.py`, re-reviewing qs-5cu's C7 FP-BAB). When reviewing a weak-lead, none of the four may be omitted:

1. **Carry forward the cumulative `n_trials`, do not reset.** The review directly reuses the `family` that the original verdict wrote to the ledger (the same research direction), and starts adding on top of the history read from `family_history(...)`: no new family, no pretending it is the first run.
2. **State the number of trials added this round.** In the research note / script output, state clearly "how many trials were added this round"; do not report only a vague cumulative total, since readers need to be able to split "old account vs new account".
3. **Fix the known measurement bias first, then rerun.** The bias the original verdict itself disclosed (C7 example: rolling beta underestimation leaving residual market exposure) must be handled before the signal is revalidated: switch to a less biased estimator (a longer window / a shrinkage estimator / Dimson and Scholes-Williams lead-lag corrections), or explicitly hedge out the residual exposure. Either works, but you cannot skip it and revalidate the same biased construction directly.
4. **Write the conclusion, positive or negative, back to the research ledger** (`docs/research-log.md` + ledger). REJECT is still a fully valid deliverable: you cannot assume that "we fixed the bias this time" means it must PASS to deserve being written up.

**Leaving it undecided requires saying exactly what is missing to settle it.** If it is still a weak-lead after review, you may not hang it up again vaguely: state explicitly "what evidence / how large a sample / how long a history is still needed to truly settle it", so that the next review (or a permanent REJECT) has a clear trigger condition, instead of being treated indefinitely as a reserve candidate that "might be rescued in the future".

## Pitfalls you will hit (learned the hard way)

- **`pct_change` forward-fills NaN by default** → it fabricates returns across delisting gaps on a masked panel. Always use `fill_method=None`.
- **Corrupt ticks manufacture fake alpha**: one unadjusted-split 7213x tick once produced +0.67 Sharpe out of thin air. Use the framework's artifact cleaning, do not trust raw prices.
- **~~Data leakage via worktree + editable install~~ (no longer true since 2026-07-11)**: the default path of `CsvBarStore()` is now the gitignored baseline cache (`quant.data.provision`), so written data does not enter git. For large batch fetches, the default `DuckDBStore` is still recommended.
- **Green-light gate**: before wrapping up, `uv run pytest -q && uv run ruff check . && uv run ruff format . && uv run mypy src`. **The whole repo is now mypy-strict 0 errors + ruff 0 errors** (hardened), and your change must keep it at 0: do not introduce new errors.
- **Check the [module map](architecture/module-map.md) before deleting/moving a module**: "0 static importers" ≠ "dead code". Agents often `import` a tool module ad hoc, run it once and throw it away, leaving no import record. Modules with role=`tool`/`kernel`/`entry` are never shrink candidates just because "nobody imports them" (the 2026-08 shrink campaign qs-6yyk deleted wrongly once; this rule is the mechanism added afterwards).

## Where cross-round memory lives

- `bd ready`: open tickets (the sole SoT; the docs-site ticket board reads bd directly at build time). `research/backlog/tickets.jsonl` is only a fallback mirror for hosts without bd, refreshed by `scripts/refresh_ticket_mirror.sh`.
- `docs/research-log.md` + `docs/ideas/`: campaign conclusions and idea explainers (**narrative**; do not hand-copy full verdict tables).
- canonical ledger `$QUANT_LEDGER` (default `~/.quant/ledger`, outside the worktree, [ADR-0009](adr/0009-canonical-ledger-outside-worktree-git-mirror.md)): the structured verdict SoT. The repo holds only the derived snapshot `research/ledger_snapshot.parquet` (refreshed by `scripts/refresh_ledger_mirror.py`); the old `research/ledger/` is gitignored. `quant scoreboard` and the web scoreboard read via `readable_ledger()` canonical → snapshot fallback; the `mkdocs` build projects this as the [research scoreboard (auto)](live/scoreboard.md) (note: the build hook `mkdocs_hooks/live_research.py` still reads the old `research/ledger/`, so the projection is empty on a fresh checkout; see bd ticket qs-yegh for the fix). **Agents must not hand-maintain the scoreboard markdown table body**.
- ~~`research/BACKLOG.md` / `backlog/*.md`~~: retired and gitignored, do not write to them any more.

## After a PR is opened: read the Cloud Reviewer

After opening a draft PR, run `uv run python -m quant.review sync --pr <N> --json` to pull the review, then `uv run python -m quant.review merge-gate --pr <N>`. **In this repo a green CI is enough to squash-merge**; Bugbot quota exhausted / not run / NEUTRAL **never** blocks a merge. When there are real findings, try to clear the inbox (best-effort). Details in the [Cloud Review loop](guides/cloud-review-loop.md) / `/consume-review`.

## Known state (rolling; for architecture onboarding see [0 · Engineer onboarding](engineer/index.md))

- The classic cross-sectional strategies (BAB / residual momentum / 52-week high) have been honestly REJECTED on the PIT universe: do not redo the work unless there is a new mechanism; see the research ledger/ideas for details.
- Crowded families remain off limits: pairs / tsmom / turn-of-month (go by `crowding_warn` + the scoreboard).
- **What data do we have? Check the registry first, do not probe over ssh**: [Data governance · data catalog](deep/data-governance.md) (granularity/depth/freshness/contract id/reader) + `config/data_contracts/`; a new dataset = a new contract + one catalog row.
- **Data SOT = fornax raw**; the default is `RawSource`, and off-host it raises `RawUnavailableError`. CI/offline baseline: `ensure_remote_baseline()` → `.baseline_cache/`.
- Landed on 2026-07-18/19, do not treat as gaps: the DecayMonitor sidecar (`DefaultDecayMonitor`, #314; the redundant Protocol was removed in qs-6yyk.3), jungle cross-modal, EODHD warehouse monitoring/status page, the cross-source reconciliation engine (`qs-m74*`), beads as the sole open-ticket store (#312).
- Cross-sectional artifact: `load_artifact("sp500_pit_adjusted", …)` (PIT + dividend-adjusted + robust_v2); to rebuild see `scripts/build_pit_artifact.py`.

## Available capabilities

The framework has been greatly extended; for the full list see the [capability cheat sheet](reference/capabilities.md). Commonly used in research:

- **`run_experiment` is now stronger**: ① the `construct=` hook, which inserts portfolio construction/risk control after the signal (`portfolio.construction.vol_target` / `turnover_blend`, `portfolio.sizing.cap_position` / `max_positions`), and once composed with the signal, the **truncation gate verifies causality automatically**; ② `engine=` swaps the backtest engine (default `VectorEngine`); ③ the result `detail` now includes `metrics` (full metrics) / `trades` (trade quality) / `oos_returns` (the gated OOS return series).
- **Stop hand-rolling features**: use `alpha.features` (`cs_zscore` / `neutralize` / `winsorize` / `lag`); for multi-signal combination use `model.combine` (`ic_weight` / `rolling_ridge`, OOS causal).
- **Parameter search goes through `experiment.search.sweep`**: it mechanically sets `n_trials = grid size`, so the DSR threshold rises automatically with the number of searches (you cannot bypass the haircut). `best()` returns only rows that truly PASS.
- **Diagnostics**: `backtest.report.format_report(res, benchmark=spy_ret)` prints a freqtrade-grade report (including regime + benchmark alpha); `backtest.regime.regime_breakdown` shows crisis exposure; `backtest.benchmark.relative_summary` shows alpha/beta/IR; `backtest.costs.realistic_cost_bps` gives realistic costs (for large caps do not use Corwin-Schultz, it overestimates; pass `spread_bps`).
- **CLI**: `uv run quant experiment` runs the chokepoint directly and prints the report.
- **e2e pattern**: every capability has a `research/*_e2e.py` demo (runs end to end on committed data + passes the gates causally); write new research scripts by following them.

## Related pages

| Direction | Page |
|---|---|
| Upstream | [0 · Engineer onboarding](engineer/index.md) · root `CLAUDE.md` / `CONTEXT.md` |
| Downstream | [Ticket-taking workflow](guides/agent-ticket-workflow.md) · [Running an experiment](guides/run-an-experiment.md) |
| Same domain | [Work in flight](work-in-flight.md) · [Cloud Review](guides/cloud-review-loop.md) |
| ADR / concepts / deep | [ADR-0001](adr/0001-strategy-stack-not-layer.md) · [ADR-0005 scout](adr/0005-scout-idea-funnel-event-log-agent-triage.md) · [capability cheat sheet](reference/capabilities.md) |

## Further reading / learning / extension

- **On this site:** [research ledger](research-log.md) · [why backtests lie](concepts/why-backtests-lie.md) · [multiple testing](concepts/multiple-testing.md)
- **Source:** [`experiment/harness.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/harness.py) · [`experiment/promotion.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/promotion.py)
- **External:** Bailey DSR/PBO; for the topic-selection iron rules, this page + `CLAUDE.md` are authoritative
