# Alpha Fleet log

Newest entry first. One entry per tick, ≤ 25 lines (CHARTER step 5).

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
