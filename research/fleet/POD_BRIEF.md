# Pod brief — what a fleet pod must deliver

You are ONE pod: one hypothesis, one claimed bd ticket, one worktree, one PR. You report to the
PM (the fleet orchestrator); do not negotiate with sibling pods. REJECT is a full deliverable —
a clean, honestly-charged REJECT with the death cause named is worth as much as a PASS.

## Before code

1. `git branch --show-current` — you must be on your pod branch inside your worktree, never
   `main`; re-check before every commit (sub-agent commits have mis-routed to local main before).
2. `uv sync --extra dev --extra backtest --extra scheduler --extra nautilus --extra web`
   (without `web`, `mypy src` reports ~27 false errors and the pre-commit hook blocks you).
3. Read the ticket's admission note (history T, trials k, breakeven Sharpe). Pre-register in the
   pod README: mechanism (who pays you and why), arms, the exact pass criteria, how many trials
   this pod will charge. Do not add arms after seeing results without charging them.
4. Read 1–2 sibling pods under `research/pods/` (podL, podM, podI) and mirror their structure.

## Contract (CI enforces all of it)

- `research/pods/pod<ID>_<name>/eval.py` — self-contained; reads `~/dataset` read-only via the
  repo's sources/helpers (CN: `quant.data.cn_ashare.cn_root()` — never build the dataset path from
  split string literals, `test_layer_discipline` rejects it); `--synthetic` offline smoke mode.
- module-level `FAMILY = "<family>"` literal; every trial via `run_experiment(family=…,
  stack=…, n_trials=<honest cumulative>, n_folds=5, cost_scenario=…, market=…,
  construct=limit_aware_construct(market), ledger_root=HERE/"ledger")`. Continuing a family →
  pass the inherited count with `use_ledger_trials=False` (see podL).
- commit `results_<label>.json` (with `family`, `verdict`, per-fold Sharpe, worst fold, 2× cost
  rerun, trial count) and `results_synthetic.json`; bare `results.json` / logs are gitignored.
- `docs/ideas/<slug>.md` from `_template.md` + mkdocs nav + `docs/ideas/index.md` +
  `config/docsgov.json` `ideas.pages` mapping for the new family.
- any `src/quant/**` change → `changelog.d/<PR#>.md` (fragment must cite `#PR`: open the PR
  first, or take the next number from `gh api repos/:owner/:repo/issues?state=all&per_page=1`).
- `uv run python -m quant.docsgov module-map --write` when imports change; ruff, ruff format,
  `mypy src`, scoped `pytest` green. `uv run python -m quant.docsgov all` before pushing.

## Running on fornax

```
FORNAX_DIR=workspace/zc/pods-run-<pod> scripts/pod_fleet.sh deploy      # commit first
FORNAX_DIR=workspace/zc/pods-run-<pod> scripts/pod_fleet.sh run <pod>
FORNAX_DIR=workspace/zc/pods-run-<pod> scripts/pod_fleet.sh status <pod>
FORNAX_DIR=workspace/zc/pods-run-<pod> scripts/pod_fleet.sh collect <pod>
```
fornax has no uv: the zc env python is used. Known data traps: jqdata index files carry a
`.XSHG/.XSHE` suffix; `audit_universe` keys must be `cn.stock.<code>`; cn_stock / cn_futures /
cn_options end 2026-07-31; EODHD-derived US data ends 2026-07-25 (mirror eod to 09-22); Robinhood
history is NOT point-in-time and pads beyond its real start with `interpolated` filler — never
backtest on it. Non-USD listings fed under `us.stock` (TO/LSE/Xetra ETFs): translate the bars into
the account currency and pass `currency={code: "<ccy>"}` + `fx_translated=True` to `book_e2e_check` —
undeclared local bars still pass the #765 currency guard silently. Long runs: launch, write the run dir +
tmux session into the ticket notes (`bd update <id> --append-notes …`; `--notes` replaces), push your
branch, and hand back — the PM resumes you next tick.

## Ledger (the PM does the canonical step)

Your trials land in the pod's scratch ledger `research/pods/<pod>/ledger` on fornax. Do NOT
edit `research/ledger_snapshot.parquet` yourself — the PM promotes your rows into the canonical
fornax ledger and refreshes the mirror during the serial merge train.

## Hand back

PR open (label `fleet`, body = pre-registration + fold table + 2× cost + regime split + trial
charge + verdict + death cause), branch pushed, ticket notes updated. Report: PR #, verdict,
headline numbers, what you would test next and why (the PM uses this to evolve the queue).
