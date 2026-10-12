# Alpha Fleet log

Newest entry first. One entry per tick, ≤ 25 lines (CHARTER step 5).

## 2026-10-12 · tick 2 (code 21e7a421 → main after #734; ledger_sync ok, CONFLICT 0 throughout)

- Resumed tick-1 pods (all three needed it; podP/podQ had never reached fornax). Merge train, serial:
  **#729 podI2 REJECT** — cheap500 excess Sharpe 0.86 vs breakeven 1.71 @k=86 (DSR p 0.35), 2× cost
  0.67, paired e2e excess −0.04%/yr vs vector +0.20%; dose-response ρ −0.84 holds, edge +0.20%/yr too
  thin. **#731 podP REJECT** — ΔSR −0.0001 [−0.006, +0.005] @k=11; no exposure (sleeve holds 1–3
  predicted-ST names/yr), precision 0.45. **#730 podQ UNDECIDED** — per-leg carry convention landed in
  src + ledger; mop2012 net 0.514 (k now 6, p 0.926) but 0.51–0.61 across pre-1990 rate × dividend
  fills ⇒ hinges on missing data. Canonical row deliberately NOT overwritten (would flip the corpus's
  only reviewable PASS on incomplete data) — overwrite once in qs-2ytu.7.
- Promoted to canonical: podI2 8 rows (incl. 4 `cn_ew_bench` basket benchmarks — own family, no
  hypothesis charge; mirror allowlists cleared), podP 5, podR 2 (run-1 IC9999-splice rows INVALID, kept out).
- Admission: ADMIT qs-2ytu.4 (k=2, 11.2y, floor 0.50), .6 (0-trial), .9 (exec measurement), .5 (k=2,
  25y, floor 0.28; queued), .7 (0-trial; queued). REJECT(admission): qs-5acp (k≈30, floor 0.68 vs
  prior 0.39), qs-6yn (k≈13, floor 0.71 vs tail-hedge ≤0.4). qs-2ytu.8 pending a universe-wide prior.
- Launched batch 2: **#734 podR research PASS, NOT confirmed** — long IC vs CSI500 TR excess OOS 1.37
  (2× cost 1.36, 2023+ 1.04, p 0.997 @k=2); execution blocked: no cn.futures market yaml → ticket stays
  open. **#733 podT DATA-PASS** — per-contract CN commodity futures from 2005 on fornax (the "10.5y" was
  a yaml/loader default) ⇒ **qs-2ytu.2 re-opened**, k=15, breakeven 0.753 @20.6y, marginal.
  **podS (#732 draft)** running on fornax (~2h); found qs-qhxw: BookNautilusEngine ignores the CNY 5
  min commission (probe in #732; local pre-push hooks red on it until #732 lands).
- Death causes this tick: DSR (podI2), exposure (podP), data (podQ). Follow-ups: qs-2ytu.7 (pre-1990
  DTB3 + dividends), .8 (ST avoidance where names are held), .9 (min-commission band).
- Next tick: collect podS; podR execution gate (cn.futures yaml + book_e2e); launch .2 / .5 / .7.

## 2026-10-12 · tick 1 (09:50–10:04 UTC; entry written by hand — the PM was cut off)

- Admission: **qs-2ytu.2 CN commodity carry → REJECT(admission)** — not a new family
  (`cn_fut_carry` k≈12→14), breakeven 1.03 vs prior ≤0.75 gross / 0.66 in-house; needs 20.4y,
  10.5y reachable. **qs-zj9f → REJECT(admission)** — prior 0.13 at 45bps vs floor 0.67.
- Launched podI2 (lockup v2, k=86), podP (predicted-ST filter), podQ (qs-kuuy.9, 0 trials).
- Evolved: qs-2ytu.6 (does 2005–2015 CN contract-level futures data exist? the carry idea died on
  history, not signal); qs-5acp, qs-6yn added to the queue.
- **Defect:** pods were spawned in the background and the PM ended its turn → `-p` stopped them
  after 10 min. podI2's fornax run had finished (R4 dose-response ρ −0.84 PASS, hash500 excess
  0.749 PASS, E1 book gap −39.5bps PASS, **E2 paired e2e excess FAIL −0.04% vs +0.20% vector**)
  but was never collected. Fixed: foreground parallel pods + `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`.

## 2026-10-12 · fleet stood up (manual, pre-tick)

- Host: chi-mini (LaunchAgent `com.quant.alpha-fleet`, `scripts/fleet_tick.sh`); compute on fornax
  via `pod_fleet.sh` per-pod run dirs; MCP disabled for the fleet process.
- Ledger unified before launch: laptop ↔ fornax `same 508 · CONFLICT 0` (20 content conflicts
  resolved toward the newer-schema, higher-charged rows; fornax originals in
  `~/workspace/zc/.quant/ledger/_conflicts/`). `ledger_sync` crash on list cells fixed (#726).
- Diagnosis: 482 mirror rows, 466 REJECT; 92% die on deflated Sharpe → admission gate added.
  Breakeven Sharpe: 22.6y×1 = 0.455 · 10y×10 = 1.02 · 5y×10 = 1.44.
- Batch 1 queue: podI-v2 lockup screen + book_e2e · qs-kuuy.9 tsmom financing re-judge ·
  CN commodity term-structure carry. Next: predicted-ST filter, IC/IM basis, qs-zj9f.
