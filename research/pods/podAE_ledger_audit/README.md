# podAE — ledger charge-integrity audit (qs-2ytu.17)

This pod checks that the multiple-testing charge is honest in both directions. It runs **0
alpha trials** (charter exemption) and changes no canonical ledger and no mirror. It proposes
rows; the PM writes them.

Every count below was measured on 2026-10-13 against three ledgers:

* the local replica `~/.quant/ledger` (534 rows);
* the committed mirror `research/ledger_snapshot.parquet`;
* a read-only rsync copy of fornax canonical `~/workspace/zc/.quant/ledger` (534 rows).

## 1. Over-charge: `xs_momentum` `full_report_e2e` (4) + `report_e2e` (4). Hypothesis falsified, keep both rows

The ticket suspected test-fixture rows had leaked into canonical. They had not:

| check | result |
|---|---|
| do the exp_ids appear in `tests/`? | **No.** They are the literal `exp_id=` values in `research/full_report_e2e.py:108` and `research/report_e2e.py:102`. These are framework demos that run xs-momentum (60d top-half, 15 megacaps) on the committed baseline, with `n_trials=4` and `LedgerRoot.canonical()`. |
| when were they written? | Before qs-ldg (2026-07-26): the rows have no `ledger_scope`. They came from `worktree_ledger_leftovers_20260704.tar.gz`, one of the 10 orphan verdicts that qs-6yyk.11 (#685, 2026-08-16) put into canonical through `promote_scratch` (`docs/changelog.md:373`). |
| why are they dated 2026-10-12? | That is the sync's arrival mtime, not the write date. On fornax all 10 #685 orphans (`xs_momentum_sweep_0..5`, `sizing_raw/capped`, `report_e2e`, `full_report_e2e`) have mtime `2026-10-12 08:35:56 UTC`. Locally, 505 of 534 row files share `Oct 12 01:49:56`. |
| can the test suite write canonical? | **No.** The full suite (`uv run pytest`, 6127 passed) left `~/.quant/ledger` byte-identical (`ls -laT` diff empty, `find -newer` empty). `tests/conftest.py`'s autouse `_isolated_canonical_ledger` holds. The 3 probes that load research scripts load them inside the test body, after the fixture has run. |
| other rows with a test fingerprint? | **None.** An AST sweep of every `exp_id=` and `family=` literal in `tests/` (99 exp_ids, 121 families) against all 534 canonical rows finds 3 exp_id hits: `e2e_mov_raw_raw`, `tabat_cn_ta_momentum_ppo`, `tabat_cn_ta_trend_adx`. All three are real research rows that `tests/experiment/test_factor_ids_key.py` copies as examples, not rows a test wrote. "No `source_script`" is not a fixture fingerprint: 493/534 rows lack it, because the column did not exist yet (qs-6yyk.25). |

Verdict: these are real backtests of the xs_momentum direction, so they stay charged (19). Moving
them out is the lenient direction. This pod does not recommend it. If the owner rules that
framework demos are not trials, the charge would go **19 → 13**: the max of the union rows'
13 and the remaining lineage 10 + 1 = 11.

ADR-0012 does not allow a red probe for a defect that is not shown to exist. Instead,
`tests/probes/test_qs_2ytu_17.py::test_the_suite_canonical_ledger_is_never_the_developer_one`
is a permanent guard on the property.

## 2. Under-charge: documented searches with zero ledger rows. Confirmed, back-fill below

Each of these families has 0 rows in local, mirror and fornax canonical. I also swept every
scratch ledger root on fornax read-only: the `_attic/2026-10-12` worktrees, `af_ledger*`,
`aq_*`, `a26_ledger`, `bscratch/batch_led`, `ens_ledger`, all `pods-run-*` and
`quant/research/pods/*/ledger`. None of these families has a row in any of them, so no real
row survives to promote. The causes, as far as each write-up records them:

* `ipo_first_month*`: the search ran in an ephemeral cloud container and wrote to a scratch
  `research/ledger`. The container was deleted (`research/rejected/post_ipo_first_month.md`
  §"Ledger caveat").
* podA/D/E/F: these pods wrote `Path("research/ledger")`, the legacy in-repo root, in the
  fornax campaign checkout.
* podF2/J/K/L: these pods wrote the gitignored pod-local `ledger/`, which was never promoted.

The repo's own instrument already tracks this:
`tests/experiment/test_pod_verdicts_reach_the_ledger.py::_MISSING_FROM_MIRROR`, 11 strict
xfails.

### Charge rule

The back-fill makes one **charge-only** row per family spelling and lineage:

    charge = max(documented / pre-registered n_trials,
                 distinct configs the committed eval script ran)

* A 2x-cost rerun of the same configuration is not a trial.
* A control arm is a trial.
* A second universe is a trial.

Each row is REJECT, has a NaN Sharpe and no gate or tearsheet columns, and carries
`charge_only=True`, `charge_provenance` and `source_script`. See
`quant.experiment.ledger.record_charge_only`. No metric was copied from any document.

### Back-fill rows and charge before → after (same on local, mirror and fornax)

| direction (registered spellings) | rows | charge before → after | provenance |
|---|---|---|---|
| `ipo_first_month` (+`_v2`, `_v3`) | 3 | **0 → 36** (20 + 12 + 4) | `research/rejected/post_ipo_first_month.md`, `research/ipo_first_month{,_model}_e2e.py` |
| `ipo_first_month_naive` | 1 | 0 → 1 (control) | same |
| `cn_vrp_overlay` | 1 | 0 → 6 | `research/rejected/cn_vrp_overlay.md` (pre-registered 6) |
| `margin_flow_long` | 1 | 0 → 5 | `research/rejected/margin_flow.md`, podD `eval.py` stability sweep |
| `margin_flow_naked_long` | 1 | 0 → 1 | podD `eval.py` raw arm |
| `margin_flow_ls` | 1 | 0 → 1 | podD `eval.py` long-short arm |
| `billboard_flow` | 1 | 0 → **7** (doc says 4) | podE `eval.py` ran 7 distinct configs: raw long, residual × 4 grid, raw LS, bench |
| `earnings_preannouncement` (+`earnings_preannounce_neutral`, **alias added**) | 3 | **0 → 41** (5 + 15 + 21) | podL `results_cn_preannounce.json` `trial_accounting` |
| `cn_call_auction` | 2 | 0 → **52** (26 zz1000 + 26 hs300) | podJ `results_zz1000.json` (26); hs300: `docs/ideas/cn-call-auction.md:56` + podJ README, no receipt |
| `cn_futures_member` | 1 | 0 → 7 | podK `eval.py` `N_NEW_TRIALS` 3 + 3 + 1 member arms |
| `cn_fut_tsmom_control` | 1 | 0 → 1 (control) | podK results |
| **total** | **16** | **0 → 158** | `charge_backfill.json` |

Not back-filled, on purpose:

* `cn_fut_carry`: podK's carry arm is already counted in podU's explicit `n_trials=15`. See
  the trial table in `research/pods/podU_cn_fut_carry06/README.md`.
* `cn_ew_bench` rows: the family already has rows with `n_trials_effective`, so
  `_cumulative_trials` would ignore a row without one. Adding them would only add noise.

Judgement calls the PM may veto, each confined to one file:

* **hs300 row** (`backfill_podJ_cn_call_auction_hs300`): evidenced only by a number in the
  doc. Delete that one parquet before promoting and `cn_call_auction` goes to 26.
* **billboard 7 vs 4**: the larger number wins by the never-lenient rule.
* **alias** `earnings_preannouncement ← earnings_preannounce_neutral`
  (`config/family_aliases.json`): podL states that the three rounds are one direction and
  charges them as 41. Without the alias the ledger reads 5 and 36 separately.

### Code shipped in this PR

* `record_charge_only` in `src/quant/experiment/ledger.py`. This extends the ledger write API;
  it is not a parallel one.
* An integrity-test exemption scoped to `charge_only` rows: they must be REJECT, NaN-Sharpe
  and sourced.
* The alias above.
* 6 new `config/docsgov.json` `ideas.pages` mappings. Without them docsgov `ideas` fails on the
  refreshed mirror.
* The probe `tests/probes/test_qs_2ytu_17.py`.

Readers were checked against the promoted ledger:

* `family_history` / `_realized_dispersion`: NaN is not a measurement, so the dispersion does
  not change.
* `scoreboard`: the family stays REJECT with `cum_trials`.
* `ledger_sync`: null cells are not hashed, so no false conflict.
* web, alpha and cli tests pass.

## PM action list (fornax canonical + local replica)

Simulated end to end on copies. Fornax canonical copy plus `promote_scratch` gives 534 + 16 =
550 rows. The mirror was refreshed from it, the edits in step 5 applied, and the result is
green: `tests/experiment`, `tests/probes`, `tests/web`, `tests/alpha`, `tests/docsgov`,
`tests/cli`, and `quant.docsgov all` (after `module-map --write`). The only failures were 3
that need `.git`, and those fail the same way on the unmodified copy.

1. **Supersede: nothing.** Move no canonical row to `_superseded/`. See §1. The over-charge
   was not real.
2. Merge this PR first. It is green against today's mirror.
3. Write the scratch rows. They are deterministic and need no data, so any host works:
   `python research/pods/podAE_ledger_audit/backfill.py`. This writes 16 parquets to
   `research/pods/podAE_ledger_audit/ledger/`. Optionally delete the hs300 parquet now (see
   above).
4. Preview, then promote into each canonical:
   * fornax (zc env python, from `~/workspace/zc/quant`):
     `python research/pods/podAE_ledger_audit/backfill.py --report ~/workspace/zc/.quant/ledger`
     (expect the table above), then
     `QUANT_LEDGER=~/workspace/zc/.quant/ledger python -c "from quant.experiment.ledger import promote_scratch; print(promote_scratch('research/pods/podAE_ledger_audit/ledger'))"`
     → `16`.
   * Local replica: the same with `~/.quant/ledger`, or `scripts/sync_ledger.sh`. Either way,
     expect 16 added on one side and 0 conflicts.
5. In **one commit**:
   * `uv run python scripts/refresh_ledger_mirror.py` (534 → 550 rows).
   * `tests/experiment/test_pod_verdicts_reach_the_ledger.py`: empty `_MISSING_FROM_MIRROR`
     to `frozenset()`. All 11 entries go XPASS.
   * `src/quant/experiment/ledger.py`: remove `podJ_call_auction`, `podK_futures_member` and
     `podL_preannounce_tail` from `LEGACY_UNCHARGED_PODS`. They go stale. Keep
     `podA_cn_vrp`, `podD_margin_flow`, `podE_billboard_flow`, `podF_preannounce_drift` and
     `podG_shareholder_count`: their committed results JSON declare no family, so the
     JSON-based instrument still cannot attribute them.
   * `tests/probes/test_qs_2ytu_17.py`: delete the `xfail` mark on
     `test_every_documented_search_is_charged_in_the_mirror` (XPASS).
   * `uv run python -m quant.docsgov module-map --write`: the `ledger.py` line count changes.
   * `bd close qs-2ytu.17` and `bash scripts/refresh_ticket_mirror.sh`.
6. Verify:
   `uv run pytest tests/experiment tests/probes -q && uv run python -m quant.docsgov all`.

## Found on the way (not acted on, for the PM's queue)

* **Unpromoted scratch roots on fornax.** There are 1012 distinct exp_ids across 283
  families, none in canonical:
  * `af_ledger` 556, `af_ledger2` 381 (alpha-forge `vault_*` screens);
  * `bscratch/batch_led` 104 (the ADR-0009 incident);
  * `a26_ledger` 59, `aq_*` 38, `ens_ledger` 2;
  * `_attic/.../quant-p3` 4 (`vault_qlib_expr`), podI 2 (`cn_ew_bench`), podAA 1.

  Whether vault screens owe canonical a charge is a policy call. It needs its own ticket.
  Reproduce with `unpromoted_charges` over those roots.
* **Harness accumulation over-charges pods that pass the total budget on every call.**
  `use_ledger_trials=True` adds `n_trials` on each `run_experiment` call. Examples:
  * podC declares 10 and is charged 120 (12 calls);
  * podG declares 6 and is charged 24;
  * podM is charged 516.

  This is conservative by design (podJ README), but it is a real over-charge class.
* **Collection-time hazard.** 58 `research/*.py` scripts bind `LedgerRoot.canonical()` at
  import. Today the tests load them only inside test bodies. A module-level import from a test
  file would bind the developer's real ledger before the function-scoped fixture runs.
* The mirror lags fornax for `pension_rebal` (1 row vs 2).
