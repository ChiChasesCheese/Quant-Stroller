## 2026-08-02 · The second verdict producer now pays the cumulative trial charge too (qs-pj1g, #629)

- **Fix**: `gate_book` calls `family_history(...)` **before building the gate** to get cumulative
  trials and realized dispersion, feeds `n_trials_effective` into the DSR gate, and writes the three
  columns `n_trials` / `n_trials_effective` / `n_trials_effective_scope` into the ledger row, the
  same convention as `run_experiment`.
- **What it fixes**: book rows used to carry only the local `n_trials`, so `_cumulative_trials` did
  not recognise them (**contributing 0**) while `_realized_dispersion` **still read their Sharpe**:
  a row that pays no trial charge could still move this family's DSR benchmark. It could go either
  way: a nice Sharpe could pull the benchmark down by lowering dispersion, or, as in pod H, a single
  row of -118.22 could push the benchmark up to 39.30.
- **This is the third entrance of the charging-integrity epic**: `unpromoted_charges` (scratch not
  promoted) and `pod_verdicts_without_ledger` (pod verdicts that cannot be traced to the ledger)
  close the other two.
- **It can only get stricter, never looser**: book verdicts now face the same cumulative bar as
  single-signal experiments.
- ADR-0004 says verdicts should come from `run_experiment` alone; until we converge there, the
  second producer must at least settle the same account.
