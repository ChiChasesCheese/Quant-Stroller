## 2026-08-02 · Survivorship criterion looks at "the last bar that traded" + retired read paths cleared (qs-g8ml / qs-q3dn, #629)

- **Fix (qs-g8ml)**: the survivorship criterion of `audit_universe` changes from "the date of the
  last row" to `_last_traded_ts`, **the last bar that actually traded** (falling back to close when
  volume is missing; if neither column exists the name carries no information and is excluded
  rather than mixed in by its last-row date). The fornax cn_stock archive pads every price file to
  the full calendar (pure NaN after delisting), so the old criterion was **always WARN**: it measured
  the padding policy, not the composition of the universe. A check that is always lit can neither
  prove nor falsify bias, and its long existence only trains readers to ignore it. This is residue
  of the withdrawn qs-ge8a: that claim was withdrawn precisely because `max(date)` can never answer
  correctly on a padded archive.
- **Fix (qs-q3dn)**: all 34 live reads pointing at the retired `market_data` root now use
  `resolve_baseline_root()` / `baseline_close_panel()`; new `baseline_ohlcv_panels()` covers the nine
  scripts that need open/high/low/volume (otherwise they would each copy the loop by hand again).
- **Equivalence was verified before replacing**: the 90 names in the retired directory are
  **identical** to `config/baseline_universe.yaml` (empty diff), so replacing the 27 `iterdir`
  scripts is equivalent; the 7 scripts with a hardcoded 15/20-name universe **keep their own
  subset** (`_baseline_subset`, with a `RuntimeError` that fails loudly on a missing name), because
  swapping them to the whole 90-name baseline would **silently change what those experiments
  measure**, which is the very class of error this round has been eliminating.
- **The probe criterion was tightened once**: the original criterion searched for the path string in
  a file, so the **comment explaining the migration** would keep it red forever. It now looks for
  executable read patterns, and a control was added showing that the tightened version still catches
  real reads and lets pure comments through. **What the criterion measures must be behaviour, not
  wording.**
