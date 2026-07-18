# 架构冒烟续证 — scout fan-out task 12（2026-07-18）

**工作区**: `.claude/worktrees/scout-fanout` (`feat/scout-fanout-qs-i2c`)  
**承接**: [`fornax_arch_smoke_2026-07-18.md`](../../../research/ops/fornax_arch_smoke_2026-07-18.md)（`research/ops/` gitignored；本文件进 plan）  
**证据**: `/tmp/arch_smoke_20260718_fanout_rebuild/`（本机未 commit）

---

## 一眼结论

| 维度 | 结论 |
| --- | --- |
| **整体** | **[~] PARTIAL** — `ensure_remote_baseline` **PASS**（90 CSV / 23s）；重建后 `audit_bars` **仍 FAIL**（close 已复权、OHL 未同尺度） |
| **fornax raw** | **PASS**（上轮）— US / FOREX / CC；AAPL `audit_bars` ohlc_sanity OK |
| **本机 raw** | **FAIL（预期）** — `~/workspace/zc/data_lake` 不存在 → `RawUnavailableError` |
| **本机 baseline（worktree 重建）** | **可加载 / OHLC audit FAIL** — `.baseline_cache` 90 标的；AAPL 2020–2024：`ohlc_sanity` **985 FAIL**（例：open≈296、close≈72） |
| **重建 baseline** | **PASS** — `export EODHD_API_KEY`（仅 shell）后 `ensure_remote_baseline()` exit 0；**未**写入 `.env` / 代码常量 / commit |

**研究路径不变**: 横截面 / PIT / 可信 OHLC → **fornax**；本机 baseline 可做 close 驱动闸门与 hermetic smoke，**不得**把 baseline OHL 当真蜡烛。重建证明问题在 **EODHD `adjusted=True` 只调 close**，不是「缺 key / 空缓存」。

---

## 探测矩阵（本 session + 上轮 fornax）

| ID | 步骤 | 环境 | exit | 结果 |
| --- | --- | --- | --- | --- |
| L1 | `raw_root` / worktree baseline | worktree | 0 | raw 不可用；重建后 `CSV_COUNT=90`；`eodhd_api_key_set=True`（env only） |
| L2 | `audit_bars(AAPL)` 重建后 cache | worktree | **2** | **FAIL** ohlc_sanity 985（low_violations）；与重建前同型 |
| L2b | `audit_bars` overnight/RP ETF | worktree | 2 | SPY/QQQ/IWM/DIA/TLT/DBC **FAIL**；GLD **ok/warn** |
| L3 | `ensure_remote_baseline()` | worktree | **0** | **PASS** root=worktree `.baseline_cache`；universe_n=90；elapsed≈23s |
| L4 | Book A baseline `podA_book_assembly/eval.py` | worktree | 0 | overnight 排除；`gate_book=PASS`；`book_e2e=ok`（gap≈−3bps @$500k）；**`research_verdict=REJECT`**（诚实） |
| R1 | SSH raw 计数 | fornax | 0 | （上轮）US/FOREX/CC 齐全 |
| R2 | fornax `RawSource` + `audit_bars(AAPL)` | fornax | 0 | （上轮）**PASS** ohlc_sanity OK |

---

## 阻塞与下一步

| # | 阻塞 | 影响 | 动作 |
| --- | --- | --- | --- |
| B1 | 本机无 fornax raw | 无 PIT panel | 继续 `scripts/fornax` / SSH |
| B2 | EODHD adjusted close ≠ raw OHL | overnight 等依赖 open 的 sleeve 不可信 | **fornax RawSource** 做 OHLC 研究；或修 `EODHDEODSource` 同尺度复权 OHL（新票，非本 fan-out） |
| B3 | — | worktree cache 已满 | 勿 commit `.baseline_cache`；本地 `QUANT_DATA_CACHE` 指向 worktree/main cache |

**未做（有意）**: 未 commit `.baseline_cache` / parquet；未把 API key 写入仓库文件；未在 fornax 上重跑全量 scoreboard。

---

## 与 Book A（task 11）的衔接

- Synthetic Book A：`gate_book` 可跑 + `book_e2e_check` ok @ $500k；`research_verdict=REJECT`（诚实）。
- Baseline Book A（重建后）：overnight `audit_bars` 仍 FAIL → 从 `gate_book` 排除 overnight；全 Book A `research_verdict=REJECT`。
- RP sleeve `book_e2e_check`（close-driven）在重建 baseline 上仍 **ok**（gap ≈ −3 bps）。
