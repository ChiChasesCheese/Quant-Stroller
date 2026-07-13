# 契约 timezone 两端强制 — mini-design(qs-eeg)

- 票据:beads `qs-eeg`(P0,module:data)。叙事档案:`research/backlog/data.md`「契约 timezone 两端强制」。
- 背景:0.2 体检轮把查询入参的 tz 归一收敛到 `quant.core.clock.to_utc`,但契约 YAML 的
  `timezone:` 字段至今只是描述(`validate_contract` 不看它),写入端(`MacroStore.write` /
  `IntradayStore.write_bars`)还在用 `pd.to_datetime(..., utc=True)` **静默本地化** naive 输入,
  archiver 的 `_pull_intraday` 有 `ts_col = df.columns[0]` 的静默回退。
- 原则:**一处声明(契约 YAML),两端强制(读端 validate、写端 assert);日频归一、分钟级拒 naive**。

## 验收标准(票据原文)

1. 契约扫描(`validate_contract` → `scripts/data_contract_scan.py` 自动覆盖)抓出人为注入的 tz 违约样本;
2. intraday 入口对 naive datetime 抛带说明的 `TypeError`,且有回归钉(测试)。

## 文件域(不越界)

| 文件 | 改动 |
| --- | --- |
| `src/quant/core/clock.py` | 新增 `require_tz_aware(value, *, context)` —— naive → 带说明的 `TypeError`(与 `to_utc` 同一个家:日频用 `to_utc` 归一,分钟级用 `require_tz_aware` 拒收) |
| `src/quant/data/contract.py` | `validate_contract` 加 `timezone` check(读端强制) |
| `src/quant/data/macro/store.py` | `MacroStore.write`:naive date → `TypeError`(写端强制,替换静默 utc=True 本地化) |
| `src/quant/data/storage/intraday_store.py` | `write_bars` naive ts → `TypeError`;`read_bars`/`record_fetch` naive 入参 → `TypeError` |
| `src/quant/data/sources/eodhd_intraday_src.py` | `fetch_bars` naive start/end → `TypeError`(替换 `_epoch` 的静默 UTC 假设) |
| `src/quant/data/ingest.py` | `ingest`/`load_bars`:`is_intraday(timeframe)` 时 start/end 必须 tz-aware(入口回归钉);**日频路径不动**(维持现状 = to_utc 边界归一已在调用方) |
| `scripts/eodhd_archive.py` | 写盘前 assert:EOD `date` 列必须无 tz offset(契约 `naive (exchange date)`);intraday 必须有整型 `timestamp` 列(契约 `UTC (via timestamp)`),删除 `df.columns[0]` 静默回退 |
| tests | `test_contract.py` / `test_macro_store.py` / `test_intraday_store.py` / `test_source_eodhd_intraday.py` / `test_intraday_cli.py` / 新 `test_archive_tz_contract.py`(importlib 加载,先例 `test_archive_concurrency.py`) |
| docs | `docs/changelog.md` 能力条目;回写 `research/backlog/data.md` |

**非目标**:不改日频 `load_bars`/`ingest`/DuckDBStore 的 tz 行为;不改契约 YAML 声明本身;
不碰 `src/quant/scout/`、`research/cn_fut*`、`quant/experiment`;不给 macro/intraday 数据集新增契约 YAML。

## 读端:validate_contract 的 timezone check 规则

契约声明解析:取 `timezone` 字段首 token(`"naive (exchange date)"` → naive,`"UTC (via timestamp)"` → UTC,
`"Asia/Shanghai"` → 具名 tz)。样本日期轴 tz 从 `_date_series` 结果读(tz-aware dtype 会保留)。

| 声明 | 样本轴 | 判定 |
| --- | --- | --- |
| naive | naive | OK |
| naive | tz-aware | **FAIL**(下游按 naive 比较会炸,硬违约) |
| tz T | aware in T(大小写不敏感) | OK |
| tz T | aware in U ≠ T | **FAIL** |
| tz T | naive,cadence=minute,有整型 `timestamp` 列 | OK(UTC 由 epoch 列承载,us.intraday 现实形态) |
| tz T | naive,cadence=minute,无 epoch 列 | **WARN**(分钟级 naive 时间戳真有歧义) |
| tz T | naive,cadence=daily/event/static | OK(日期粒度下 naive 即"T 时区日历日",无歧义 —— cn 全家 / fx/crypto raw 现实形态) |
| — | 无可解析日期轴 | 跳过(freshness 已单独 WARN) |

严重度设计使 fornax 现实对账扫描在真实数据上零新增误报(cn 全家 naive 日期 + Asia/Shanghai 声明 = OK;
us.intraday naive datetime 列 + int timestamp 列 = OK),而注入违约(naive 声明配 tz-aware 样本、
UTC 声明配 America/New_York 样本)必被抓出。

## 写端:落盘前 assert(fail-loud,不静默修复)

- `MacroStore.write`:incoming `date` 解析后 `dt.tz is None` → `TypeError`(指导:生产端用
  `pd.to_datetime(..., utc=True)`);合法输入行为不变(所有现役 MacroSource 均已产出 tz-aware UTC)。
- `IntradayStore.write_bars`:incoming `ts` naive → `TypeError`;合法输入行为不变。
- `scripts/eodhd_archive.py`:`_rows_to_parquet` 若有 `date` 列,值含 tz offset(`+HH:MM`/`Z`)→
  `ValueError`(vendor 漂移检测);`_pull_intraday` 无整型 `timestamp` 列 → `ValueError`(删静默回退)。

## 入参分频段

- 日频:维持现状(`to_utc` 边界归一,调用方已收敛,本票不动)。
- intraday(`is_intraday(timeframe)`):`load_bars`/`ingest` 入口 + `EODHDIntradaySource.fetch_bars` +
  `IntradayStore.read_bars`/`record_fetch` 对 naive `start`/`end` 抛 `TypeError`,消息说明
  "分钟级 naive 时间戳有歧义,请传 tz-aware(如 `datetime(..., tzinfo=UTC)`)"。
  CLI `_parse_date` 已返回 tz-aware UTC,CLI 路径不受影响。

## TDD 垂直切片顺序

1. contract:naive 声明 + 注入 tz-aware 样本 → FAIL(timezone check 出现)
2. contract:UTC 声明 + UTC 样本 OK / America/New_York 样本 FAIL
3. contract:Asia/Shanghai 声明 + naive 日频样本 OK;minute 声明分支(epoch 列 OK / 无 epoch WARN)
4. MacroStore.write:naive → TypeError;aware 行为不变(现有测试回归)
5. IntradayStore:write_bars naive ts / read_bars naive start / record_fetch naive → TypeError
6. EODHDIntradaySource.fetch_bars:naive start → TypeError(守卫先于网络与 key 检查,零网络)
7. load_bars/ingest:intraday + naive → TypeError(入口回归钉)
8. archiver:date 列带 offset → ValueError;intraday 无 timestamp 列 → ValueError

## 验证

- 全量 `uv run pytest` + `ruff check` + `ruff format` + `mypy src`(动过的文件零错)。
- 新旧对比(管线改动票):合法输入(现有全部测试样本)下新旧路径行为逐位一致 —— 由现有
  1500+ 测试全绿背书;行为差异**只**出现在违约输入上(旧 = 静默本地化/静默回退,新 = fail-loud),
  差异逐条列在 PR 正文,这正是票据要的行为变化。

## 评审修订(fresh-context 8 角度评审后,同 PR 落地)

正确性(评审实测验证于 pandas 2.3):

1. **混合 offset 崩溃类**:`pd.to_datetime`(无 utc=True)对跨 DST 混合 offset 列返回 object
   dtype,`.dt` 直接 AttributeError——contract/两 store 三处守卫会在合法输入上先崩。修复:
   `clock.require_series_tz_aware`(列级共享 helper,全 aware 任意形态归一 UTC、naive fail-loud)
   + contract 的 `_axis_tz`(dtype 级探测,mixed → FAIL verdict 而非异常)。
2. **负偏移漏检**:`_assert_dates_naive` 正则原来只拦 `+HH:MM`/`Z`,漏 `-05:00`(美东 vendor
   最可能的漂移形态);修为 dtype 快路径 + `[+-]\d{2}:?\d{2}$|[Zz]$`。
3. **FixedOffset 误 FAIL**:`+08:00` 轴 vs 声明 `Asia/Shanghai` 字符串不等;修为 `_tz_matches`
   按样本首尾 utcoffset 等价判定。
4. **epoch 载体列反硬编码**:分钟级豁免从硬编码 `timestamp` 列改为解析声明的 `(via <col>)`
   注记(`_via_column`)——声明是唯一出处。
5. **archiver 爆炸半径**:契约断言只对 fresh vendor 帧生效(遗留 parquet 合并容忍,增量路径
   不再 O(history) 重验已验数据);t1 tier 补 per-symbol `_fail` 记录(镜像 t0 先例),vendor
   漂移不再击穿整个归档进程。
6. **守卫旁路**:`IntradayStore.read_bars` 的 tz 守卫提到 `path.exists()` 早退与 parquet IO 之前
   (契约不随本地缓存状态漂移);`MacroStore.write` 校验提到帧级(消除部分写窗口)。

以上每条都有对应回归钉(test_contract / test_macro_store / test_intraday_store /
test_archive_tz_contract)。
