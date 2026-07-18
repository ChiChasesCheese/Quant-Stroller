# Task 12 — Fornax / baseline data readiness

## Goal

修本机 baseline OHLC 复权错位；明确 fornax vs local 研究路径。

## Steps

1. Confirm fornax SSH / `QUANT_RAW_ROOT` docs path.
2. Rebuild `.baseline_cache` via `ensure_remote_baseline()` when `EODHD_API_KEY` present (**do not commit**).
3. Re-run smoke: `audit_bars` on a liquid name; `ohlcv_panels` only on fornax.
4. Update or append `research/ops/fornax_arch_smoke_*.md` with new evidence.

## Acceptance

- [x] Documented PASS/FAIL matrix refreshed（plan 内 `fornax_arch_smoke_2026-07-18_fanout.md`）
- [x] Local researchers know when to use fornax（OHLC/PIT → fornax；baseline close-only / hermetic）
- [x] `TODO.md` row 12 → `[x]` — rebuild done；`audit_bars` 仍 FAIL（EODHD adjusted close vs raw OHL），诚实记录

## Session evidence (2026-07-18 rebuild)

| Step | exit | Note |
| --- | --- | --- |
| `ensure_remote_baseline()` | 0 | 90 CSV → worktree `.baseline_cache`（gitignored） |
| `audit_bars(AAPL)` 2020–2024 | 2 | ohlc_sanity 985 FAIL |
| Book A baseline eval | 0 | overnight excluded；`research_verdict=REJECT` |
