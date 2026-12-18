# Verification: backtest gates + old-vs-new pipeline e2e comparison: detailed guide

Verification is the biggest difference between this pipeline and generic auto-resolvers: for a
generic ticket "tests green = done", while a quant ticket must also pass the **statistical gate +
execution gate + (when changing the pipeline) old-vs-new reconciliation**. The number-one failure
mode of industry agents is "marked complete without verifying / the verification is fake". The
countermeasure is the **gate hardness ladder** (industry consensus): in-prompt self-check < a goal
condition re-evaluated each turn < deterministic hook/CI < an independent fresh-context verifier.
This repo's implementation: every gate leaves a **machine-readable receipt**, and stays alert to
reward hacking: green tests do not mean the right thing was tested (suppressing errors, mocking
away the logic under test, and producing "pretty" numbers on bad data are all green fake
verifications; `audit_bars` coming before the backtest exists for exactly this reason).

## A. Strategy tickets (those coming out of strategy-research.md)

The full discipline is in `routine.md` (tightened acceptance criteria (I)+(II)); only the
pipeline hook points are listed here:

1. **Audit the data first**: for each symbol, `audit_bars(df, symbol=...).raise_if_failed()`, and
   add `audit_universe` for a basket. FAIL = data unusable, switch source or drop; each WARN's
   handling is explained in the research note. **Paste the `audit_bars(...).to_dict()` JSON
   receipt in the PR body** (a mandatory deliverable).
2. **Research gate**: `run_experiment(...)`: pass `market=` (automatic annualization + trade_mode
   gate + MarketStructure constraints); `use_ledger_trials` is on by default (cumulative DSR; the
   ledger remembers the historical n_trials, do not bypass it). purged-CV / DSR / PBO are this
   repo's differentiating capability; a bare Sharpe must not replace them.
3. **Execution gate**: for a single strategy, NautilusEngine; for a whole-book weight panel, go
   through `book_e2e_check` (shared account, lot-size rounding, price-limit order suppression).
   The two gates share the same cost basis (`commission_bps` aligned).
4. **`promote([Candidate(...)])`**: confirmed = research AND execution; the verdict is written to
   the ledger.
5. Cross-sectional tickets must use a PIT universe (`sp500_close_panel` / `cn_panel`); for the
   blacklisted symbols and the ban on a "single hand-picked symbol headline", see routine.md.

## B. Engineering tickets: past/new comparison when touching the pipeline/engine/data layer (mandatory)

**Criterion**: the change lands in `backtest/`, `experiment/`, `data/` (source/store/panel), or
any path that affects reproducing existing ledger numbers -> this section is mandatory; a purely
additive capability (touching no old path) may be exempt, but the PR must say so explicitly:
"old path untouched, backed by `git diff --stat`".

Procedure (precedent: `research/book_e2e_framework_compare.py` + the frozen `.json`):

1. **Freeze the input**: fix the symbol set + time window + parameters, written as a re-runnable
   script `research/<name>_compare.py` (idempotent; the ledger dedups by exp_id).
2. **Run the old path and the new path once each**, with output aligned into one table: a
   line-by-line diff of the core numbers (CAGR/Sharpe/MaxDD/trade count).
3. **Verdict**:
   - numbers identical digit for digit -> pass directly (two independent implementations agreeing
     can count as cross-validation, the unexpected upside of the 2026-07-04 collision);
   - a diff exists -> **explain it to its root cause** (accounting convention? cost model? data
     version?) and write it in the comparison script's docstring. An unexplainable diff =
     verification fails; go back to the implementation. Lesson: the old `sampled_e2e` misreported
     an accounting-convention difference as a -711bps execution gap when the real one was -32bps;
     the comparison framework itself can also be wrong, so when a diff is large, suspect the
     comparison method first.
4. **Freeze the receipt**: write the comparison result JSON to `research/<name>_compare.json`
   (committed), and paste the summary table **+ comparison chart** in the PR (old-vs-new overlay
   / diff attribution, mandatory, see `docs-viz-changelog.md`): a single total-difference number
   is not enough; the chart must locate in which segment the difference arises.

## C. Data tickets: cross-source reconciliation

When changing/adding a data source, reconcile against an independent second source (precedent:
`scripts/reconcile_eodhd_yahoo.py`, corr + a split-day alignment check), and put the receipt in
the PR. Mind the convention differences between sources (EODHD close is the as-traded raw price,
so reconciliation must first do a split-basis rebase): **let the reconciliation framework prove
itself first, then talk about whether the data is right**.

## What to do when verification fails

An honest fail is a legitimate exit (worth more than a forced PASS, per the original routine.md):
- Strategy ticket -> `research/rejected/<name>.md` + move the backlog entry to REJECTED + still
  write the docs/ideas explainer page;
- Engineering ticket -> turn the PR to draft and explain the blocker, or shrink the scope to a
  verifiable subset and re-tier.
