## 2026-10-12 · podI2 lock-up-expiry avoidance screen v2: the 500-name deployable basket is REJECT (qs-2ytu.1, #729)

- **Research verdict**: on the lot-feasible 500-name zz1000 basket, `cn_lockup_supply` has excess
  (screened - unscreened) Sharpe **0.86 @86 trials**, DSR P=0.35 (bar 1.706) -> **REJECT**, cause of
  death R1; 2x cost 0.668, paired execution excess e2e -0.04%/yr (vector +0.20%). The dose-response
  of -0.84 is still monotonic: the mechanism is there, the deployable form is dead. See the last
  section of [Lock-up expiry](ideas/cn-lockup-expiry.md) and
  `research/pods/podI2_lockup_v2/results_zz1000.json` (#729).
- **Change**: in the merge train the PM promoted podI2's 8 rows (4 `cn_lockup_supply` rows @
  n_trials=86, 4 `cn_ew_bench` benchmark rows) into the canonical ledger and refreshed the mirror;
  so `LEGACY_UNCHARGED_PODS` drops `podI_lockup_supply`, and `_MISSING_FROM_MIRROR` clears two
  `cn_lockup_supply` entries and all 6 `cn_ew_bench` arrears (that check is judged per family)
  (#729).
