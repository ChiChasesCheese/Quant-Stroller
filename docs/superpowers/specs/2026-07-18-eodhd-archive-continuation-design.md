# EODHD raw 归档续跑 + 消费缝 — design

**Date:** 2026-07-18
**Status:** planned (tickets filed; sequential pickup)

## Problem

一次数据覆盖复盘(对方那张「12/65 市场、只下 EOD」的图)半对半错:很多「没搞」其实是
**归档半途停工**或**刻意不走 EODHD 那条路**,不是 fornax 空空如也。实测 `~/workspace/zc/data_lake`:

- 归档器 `scripts/eodhd_archive.py` 在 **2026-07-13T03:49Z 跑到 t2 中途停工**:`lists`+`t0`(intraday
  543 票×三档)+`t1`(全史 EOD,US 60,951 含退市 + FOREX/CC/GBOND/INDX)**已完整**;`t2` 只跑完 **div
  (5,169 文件 / 13,472 key)**,**splits 从未跑**;`t3` **sentiments 从未启动**。0 条 failure。
- 反直觉的真相:**`raw.py`(唯一合规读取器)今天不读 div/splits/sentiments**——只读 `eod/<EX>/<code>.parquet`
  的 `adjusted_close` + `symbol_lists`。所以 bars/panel 今天就能加载,缺口不 gate 现有回测;但也意味着
  **补数据若不配套建 provider 缝,就是 dead weight**。
- 契约此前从未成文(per-endpoint 文件名分歧、done.txt 幂等回放、退市冻结、div key>文件)——已由
  **ADR-0006** 钉下。

目标:**把契约写准且证明可回放**(ADR-0006 + 一个契约测试),**只补真正能被消费的缺口**(div、sentiments),
splits 作低优审计资产补齐,并为新端点加**最小 reader/provider 缝**使其可进闸门。

## Design

两段:**R(resume 归档,fornax 数据票)** 与 **C(consume 缝,repo 代码票)**。R 先行,C 依赖 R 的产物。

### R. 续跑归档(幂等,可安全重跑)

在 fornax `~/workspace/zc/data_lake` 下续跑(遵 CLAUDE.md fornax 铁律:只在 `~/workspace/zc`、
conda `zc`、tmux + 日志轮询,不 commit):

```
tmux new -d -s eodhd_resume \
  "~/miniconda3/envs/zc/bin/python scripts/eodhd_archive.py \
     --root ~/workspace/zc/data_lake --tiers t2,t3 --loop \
     > research/logs/eodhd_resume.log 2>&1"
```

- **无 `--resume`**:重跑即刷新,`done.txt` 幂等跳过已完成 key(ADR-0006)。t1/lists 不动。
- `t2` 会补齐剩余 div 并首次抓 splits;`t3` 首次抓 sentiments(增量,`from=2015-01-01`)。
- **验收(replayable 证据)**:跑完后 `manifest.jsonl` 应出现 `splits`、`sentiments` key 前缀;
  `raw/eodhd/` 应出现 `splits/US/*.json`、`sentiments/US/*.parquet`;**立即再跑一次同命令应近乎全跳过**
  (幂等自证)。记录 before/after 的 `cut -d'"' -f4 manifest | ...` key-prefix 计数到 research-log。
- splits 走**低优**:预算紧时先保 div+sentiments(权重 sentiments=10 最贵),splits(权重 1)可单独一轮补。

### C. 消费缝(让新端点可进 bundle)

在 `raw.py`(唯一 sanctioned reader,勿直开文件)加**读时视图**,并在 provider 层挂 requirement key:

- **div → 分红/总收益轴**:`raw.py::raw_dividends(exchange, code) -> DataFrame[ex_date, value, currency]`
  (读 `div/US/<code>.json`,退市 fallback 同 eod 的 `.`→`-`)。新 `DataProvider` 供 requirement key
  `dividend`(或组合成 `total_return` 面板:eod adjusted_close 已含分红复权,故 div 端点主要用于
  **显式股息率因子** + 现金流研究,不是重算 total-return)。契约测试锚定字段与 ex-date PIT(除息日后可见)。
- **sentiments → crossmodal 轴**:`raw.py::raw_sentiments(code) -> DataFrame[date, polarity, count]`
  (读 `sentiments/US/<code>.json`——写端是 JSON,不是 parquet)。provider 供 requirement key `sentiment`,喂现有
  `crossmodal_jungle` family(见 cross-modal-jungle spec)。**PIT 严格**:情绪按日对齐、T 日只见 ≤T。
- **splits → 审计-only**:`raw.py::raw_splits(exchange, code)`(读时视图,无 provider)。用于对 EODHD
  `adjusted_close` 的独立复权交叉审计(data-health),不进研究 bundle。

每个新 reader 用 **mirror-adapter-test** 镜像既有 `raw_bars` 测试(tests-as-spec:列序、tz、退市 fallback、
缺文件 `FileNotFoundError` 提示跑归档器)。

### 契约/回放测试(hermetic)

一个 `tests/data/test_eodhd_archive_contract.py`:用 `tests/fixtures/eodhd/` 的小样本断言 ADR-0006 的
**path/key 约定**(eod 无后缀、intraday 带 `.US`、div/splits `.json`、code `.`→`-`)与 `done.txt` 幂等语义
(同 key 二次 `_finish` 不重复抓)。这是「契约 accurate + replayable」的 CI 锚点。

## Scope / 非目标(明确排除,各自独立未来票)

- **65 所股票 EOD 扩展**(TW/EM/北欧…):**新产品决策,不是漏下的 SoT**。11 国已在 `~/dataset/stock_data`
  npz(`crossasset.py::global_equity_panel`),CN 在 `~/dataset/cn_stock`(jqdata)。扩所另开 epic。
- **news 全文**(vs sentiment 聚合):可能要升 All-In-One 档;本轮只做 sentiment 聚合(当前档可下)。
- **mutual fund NAV / Bulk EOD**:无独立价值轴 / 机制等价,不做。
- **fundamentals**:美股走 **EDGAR**(`derived/edgar_records`)、A 股走 **jqdata financials**;**不**用 EODHD
  fundamentals(403 且非 SoT)。options/macro/insider 同理走各自既有路径。

## Verification(propshop 闸)

- 数据票:manifest 出现新 key 前缀 + 二次跑幂等 + 无 failure;契约测试绿。
- 代码票:新 reader/provider 过 `resolve_bundle`(缺轴 `LookupError`、重名 `ValueError`);无前视
  (sentiment/div 严格 PIT);scoped `pytest` + `ruff` +(改 src)`mypy` 绿。
- 消费自证:至少一个 smoke——用 `sentiment` 轴在真 US panel 上跑一次 crossmodal 挖矿到 gate(REJECT 也算
  交付),证明新轴确实可被 alpha 消费,而非 dead weight。
