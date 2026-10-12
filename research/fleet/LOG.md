# Alpha Fleet log

Newest entry first. One entry per tick, ≤ 25 lines (CHARTER step 5).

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
