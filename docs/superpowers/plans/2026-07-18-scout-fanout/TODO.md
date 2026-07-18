# Scout Fan-out Master Todo

**Feature**: Top scout tickets → TDD 实现 → research/execution 双闸 → Book A 拼装  
**Date**: 2026-07-18  
**SoT tickets**: beads (`bd`); 本目录只做编排，不替代 `research/backlog/tickets.jsonl`  
**Driver**: `scripts/agent_fanout/Invoke-ScoutFanoutAgents.ps1`

## Progress legend

- `[ ]` pending
- `[~]` in progress / partial WIP already in tree
- `[x]` done (agent marked + acceptance green)

## Master checklist

| # | Task file | Bead | Status | Notes |
|---|-----------|------|--------|-------|
| 00 | [tasks/00-bootstrap-seams.md](tasks/00-bootstrap-seams.md) | — | [x] | 缝表已写入各 task；编排目录就绪 |
| 01 | [tasks/01-qs-i2c-relief-gated.md](tasks/01-qs-i2c-relief-gated.md) | `qs-i2c` | [x] | hermetic 20 tests + contract；`podC_relief_rotation/eval.py --synthetic` → REJECT（诚实 n_trials=10, family=`relief_gated_rotation`）；fornax real 未跑 |
| 02 | [tasks/02-qs-wkf-index-reconstitution.md](tasks/02-qs-wkf-index-reconstitution.md) | `qs-wkf` | [x] | unit 10 passed；`podB_index_recon/eval.py --smoke` → REJECT（n_trials_honest=8, family=`index_reconstitution`）；fornax PIT 实盘路径已文档化、本机 skip |
| 03 | [tasks/03-qs-9hf-crypto-clock-phase.md](tasks/03-qs-9hf-crypto-clock-phase.md) | `qs-9hf` | [x] | hermetic 10 tests；family=`crypto_clock_phase`；`--synthetic` → REJECT（cost wall + DSR）；live → SKIP（无 EODHD/IntradayStore） |
| 04 | [tasks/04-qs-bjn-scout-seeds-r3.md](tasks/04-qs-bjn-scout-seeds-r3.md) | `qs-bjn` | [~] | DEFER per bead — skipped in fan-out |
| 05 | [tasks/05-qs-16q-expiry-day.md](tasks/05-qs-16q-expiry-day.md) | `qs-16q` | [x] | hermetic 9 tests; family=`expiry_day_flow`; `--synthetic` → REJECT (cost wall); `--live` → SKIP (无 EODHD 5m) |
| 06 | [tasks/06-qs-2lk-scout-source.md](tasks/06-qs-2lk-scout-source.md) | `qs-2lk` | [x] | OpenAlex Works fetcher + hermetic 4 tests; `scout(openalex_max=0)` 默认不破 arXiv/GitHub |
| 07 | [tasks/07-qs-54e-fill-timing.md](tasks/07-qs-54e-fill-timing.md) | `qs-54e` | [x] | `fill_timing` helper + opt-in WARN in detail；默认 VectorEngine 成交不变 |
| 08 | [tasks/08-qs-qst-tsbootstrap.md](tasks/08-qs-qst-tsbootstrap.md) | `qs-qst` | [x] | pure numpy circular block-bootstrap Sharpe CI + note vs PSR；7 hermetic tests；**未**焊进 production gates |
| 09 | [tasks/09-qs-8k4-llm-distill.md](tasks/09-qs-8k4-llm-distill.md) | `qs-8k4` | [x] | 调度设计 + `distill` rails（配额/幂等）；CI 无 LLM |
| 10 | [tasks/10-qs-bc9-rmt-cov.md](tasks/10-qs-bc9-rmt-cov.md) | `qs-bc9` | [x] | `rmt_denoise_cov` + `FactorModel.fit(rmt_denoise=)` opt-in；非 alpha |
| 11 | [tasks/11-book-a-assembly.md](tasks/11-book-a-assembly.md) | book | [x] | `podA_book_assembly/eval.py`：synthetic+baseline 可跑；`gate_book`+`book_e2e`@$500k；overnight OHLC 不可信→全 Book A `REJECT`；不含 expiry/clock |
| 12 | [tasks/12-fornax-baseline-ready.md](tasks/12-fornax-baseline-ready.md) | ops | [x] | `ensure_remote_baseline` **PASS**（90 CSV）；重建后 AAPL/`overnight` ETF `audit_bars` **仍 FAIL**（close≠OHL）；Book A baseline `research_verdict=REJECT`；证据 [fornax_arch_smoke_2026-07-18_fanout.md](fornax_arch_smoke_2026-07-18_fanout.md) |
| 13 | [tasks/13-final-acceptance.md](tasks/13-final-acceptance.md) | — | [x] | scoped+expanded pytest 绿；fan-out ruff/mypy 绿；04 DEFER；12 rebuild PASS 但 OHLC audit 仍 FAIL（已文档化） |

## Global acceptance criteria

1. 每张 research 票：TDD 红→绿；零网络 hermetic tests；有 lookahead/截断不变性反例（信号类）。
2. 一方向一 `family`；只扩四个 ABC 缝；诚实 `n_trials`；REJECT 可交付。
3. 不放宽 `cost_profile` / A 股手数；资金假设 <$0.5M。
4. 横截面/PIT 研究以 fornax 为准；本机 baseline 不可信 OHLC 时不得假装 PASS。
5. 每任务结束：scoped `pytest` + `ruff` 绿；改了 `src/` 则 `mypy src` 绿。
6. 完成时更新本文件对应行 `[x]`，并 `bd update` / close（若验收过闸）。

## How to run agents

```powershell
# from repo root (pwsh on macOS/Linux/Windows)
pwsh -File scripts/agent_fanout/Invoke-ScoutFanoutAgents.ps1
# or single task:
pwsh -File scripts/agent_fanout/Invoke-ScoutFanoutAgents.ps1 -Task 01
```

## Do not

- 写 `research/backlog/*.md` checkbox 票（已退役）
- commit bars / parquet / duckdb / `.baseline_cache`
- 平行实现 `qs-n02` PEAD（PR#187 in flight）
- 复做已 REJECT 家族（pairs / TSMOM / TOM / BAB / funding / CN carry…）
