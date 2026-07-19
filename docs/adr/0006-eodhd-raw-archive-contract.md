# EODHD raw 归档契约:tier 调度 + done.txt 幂等回放 + per-endpoint 路径

2026-07-18。`scripts/eodhd_archive.py` 是 `raw/eodhd/` 的**唯一写入器**,`src/quant/data/raw.py`
是**唯一读取器**(`test_layer_discipline` 强制)。归档曾在 2026-07-13 跑到 t2 中途停工(div 部分完成、
splits/sentiments 从未跑),复盘时把这套已成型但从未成文的契约钉下来,让续跑与新增端点有据可依。

## 决定

**1. tier 调度(fetch scheduling)。** 归档按 tier 分批,`--tiers` 默认 `lists,t0,t1,t2,t3`:

| tier | 端点 | universe |
|---|---|---|
| `lists` | `exchange-symbol-list/<EX>` → `symbol_lists/<EX>.json` | US(+delisted)/FOREX/CC/GBOND/INDX |
| `t0` | intraday 1m/5m/1h | S&P500 当前成分 + 22 CORE_ETF + 10 FX_MAJOR + 12 CC_TOP |
| `t1` | 全史 EOD | US{Common/ETF/Preferred} 在市**且退市**(无生存者偏差)+ 全 FOREX/CC/GBOND/INDX |
| `t2` | div + splits(`from=1990-01-01`,全量替换) | US 股票集 |
| `t3` | sentiments(增量,`from=2015-01-01`) | US Common Stock 在市 |

credit 权重 `{list:1, eod:1, div:1, splits:1, intraday:5, sentiments:10}`;日预算 `--budget`(默认 90k),
每 250 请求对 `/api/user`.`apiRequests` 真值自校准(`spent=max(local,server)`,错误权重猜测炸不了真 cap);
`--loop` 时耗尽睡到次日 UTC 00:10 再续。

**2. done.txt 幂等回放(replay contract)。** **无 `--resume` flag——重跑即刷新**。每个 worker 先算一个
`key`,`if key in self.done: return`;完成后 `_finish` 追加一行到 `_state/manifest.jsonl` 并把 key 写进
`_state/done.txt`(启动时 `self.done = set(done.txt)`)。抓什么是 `(文件存在? 退市? 已存最大日期)` 的纯函数。
key 里的月/日戳 = 新鲜度节流闸:

- `eod/<EX>/<code>`(退市**冻结**,无日期→永不重拉) 或 `eod/<EX>/<code>/<YYYY-MM-DD>`(在市,按日)
- `div|splits/US/<code>`(退市冻结)或 `.../<code>/<YYYY-MM>`(在市,按月)
- `intraday/<interval>/<sym>/<YYYY-MM-DD>`;`sentiments/US/<code>/<YYYY-MM>`;`list/<EX>/<YYYY-MM>`

**回放粒度 = per-symbol-per-endpoint,不是 per-row**:key 只在整条序列抓完写盘**之后**才落;中断的标的
不留 key,下轮整票重抓。EOD 增量重抓 `OVERLAP_DAYS=7` 窗并做 `_basis_matches`(close/adjusted_close
差 <1e-3):吻合→append,vendor 跨拆股/分红 restated→整票重抓,**一个文件绝不混两套复权基准**。

**3. per-endpoint 路径与文件名(有意分歧,不统一)。** 文件名约定按端点不同,读取器已按此适配,**不重命名既有数据**:

写端文件名一律走 `_safe(code)`,它**只做 `/` → `_`**(FOREX/CC 的 `EUR/USD`→`EUR_USD`),**不动 `.`**。

- `eod/<EX>/<code>.parquet` —— **无交易所后缀**。列:`date, open, high, low, close, adjusted_close, volume`。
  这是 `raw.py::raw_bars` 唯一读的端点。share class 的 `.`→`-`(如 `BRK.B`→`BRK-B`)是
  **`raw.py` reader 的 fallback**(research symbol ↔ EODHD Code 对齐,EODHD 的 Code 本就是 `BRK-B`),
  **不是写端 `_safe` 的转换**。
- `div/US/<code>.json` —— 无后缀;字段含 `date, value, unadjustedValue, currency, period, *Date`。
- `splits/US/<code>.json` —— (新端点)镜像 div 约定。
- `intraday/<interval>/<sym>.US.parquet` —— **带 `.US` 后缀**(与 eod 不同);`raw.py` 不读它。
- `sentiments/US/<code>.json` —— (新端点)`sentiments` 端点写 JSON(非 parquet),按日 dedup 增量;`raw.py` 不读它。

## 关键取舍(为何这样,别"修好它")

- **splits 不在 bars 关键路径**:`raw.py` 依赖 EODHD `adjusted_close`(拆股已烘进复权价),**不读 splits 表**。
  归档 splits 仅为 corporate-actions 完整性 + 独立复权重建/对 EODHD 复权的审计,**低优、off-critical-path**。
- **div key 数 > 文件数属正常**:无分红的票也记 done(`path=None, count=0`),13,472 key 对 5,169 文件即此。
- **退市票冻结**是有意的:历史不再变,冻结 key 避免每轮重抓,是预算与生存者无偏 universe 能共存的关键。
- **幂等靠 append-only 日志而非 DB**:与 ADR-0004(experiment ledger = 事件日志)同构,fornax 上单写入器、
  可 `tail`、可 rsync,不引入 RDBMS。
- **物理根 `~/workspace/zc/data_lake` 暂不改名**(ADR-0002 已述);代码用 `$QUANT_RAW_ROOT`。

## Consequences

- 续跑停工:`eodhd_archive.py --tiers t2,t3 --loop` 即补齐 div、跑 splits+sentiments;t1/lists 已完整,幂等跳过。
- 新增端点(splits/sentiments)须遵此路径约定并复用 `_finish/done.txt`;新增 reader 缝走 `raw.py` 而非直开文件。
- 归档器是 vendor 私有写入器,与 `DataSource` 归一化缝(raw→bars)解耦;新 vendor = 新 `raw/<vendor>/` 分区 + adapter。
