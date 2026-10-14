## 2026-10-13 · Ledger charge-integrity audit: charge-only back-fill + fixture-leak hypothesis falsified (qs-2ytu.17, #752)

- **New**: `quant.experiment.ledger.record_charge_only` records the trial count of a
  documented search whose ledger rows were lost (ipo_first_month 36, podA/D/E/F/F2/J/K/L).
  The row is REJECT, has a NaN Sharpe and no gate columns, and carries `charge_only` /
  `charge_provenance` / `source_script`. It can only raise a charge.
  `tests/experiment/test_ledger_integrity.py` exempts these rows, and only these, from its
  finite-Sharpe rule. The 16 rows are in `research/pods/podAE_ledger_audit/backfill.py`
  (0 → 158 trials). The PM promotes them. (#752)
- **Changed**: `earnings_preannounce_neutral` is registered as an alias of
  `earnings_preannouncement`, because podL charges the three rounds as one 41-trial
  direction. Six `ideas.pages` mappings were added for the back-filled spellings.
- **Finding**: the `xs_momentum` rows `full_report_e2e` / `report_e2e` are real
  framework-demo runs, not leaked test fixtures. #685 promoted them, and the 2026-10-12 date
  is the sync mtime. A full pytest run left `~/.quant/ledger` unchanged. Probe:
  `tests/probes/test_qs_2ytu_17.py`.
