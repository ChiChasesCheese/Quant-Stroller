# F1 暴露扩充:size + 行业哑变量(US 静态非-PIT 表)

- 日期:2026-07-11
- 票据:`research/backlog/risk.md` 的「F1 暴露扩充:size + 市场截距 + 行业哑变量(P0-infra)」
- 范围(本 PR):**size + 行业哑变量两个子项**。市场截距子项已在 main 完成
  (`style_exposures(..., market_intercept=True)`,`research/f1_market_intercept_e2e.py`
  实测逐日横截面 R² 中位数 3.98% → 22.81%,已过 15% 门槛)。

## 目标

当前五风格(momentum / short_reversal / volatility / beta / liquidity)**恰好没有 size**——
对以微盘为主力的 book,size 是最大的一个未度量暴露(size 溢价正来自小 cap 那一头)。行业哑变量
`sector_dummies` 已存在于 `src/quant/risk/exposures.py` 但从未接进 `style_exposures` 的输出。
本 PR 把这两块作为**默认关闭、向后兼容**的可选参数接进 `style_exposures`。

## 接缝(唯一改动的产品代码文件)

`src/quant/risk/exposures.py::style_exposures`。新增四个 keyword-only 参数:

| 参数 | 类型 | 默认 | 作用 |
|---|---|---|---|
| `shares_outstanding` | `pd.Series \| Mapping[str,float] \| None` | `None` | 静态流通股数(index/keys = 列名 ticker) |
| `sector_map` | `Mapping[str,str] \| None` | `None` | ticker → GICS sector |
| `size` | `bool` | `False` | True 时新增 `"size"` 暴露 = z-scored `ln(shares_outstanding × close)` |
| `sector` | `bool` | `False` | True 时把 `sector_dummies(sector_map, index, columns)` 的各面板并入输出 |

**行为**:

- `size`:进 `raw` 字典(在 liquidity 之后),因此走与其它风格因子相同的 `standardize` 路径
  ——`standardize=True`(默认)时逐日横截面 z-score,`standardize=False` 时是原始 `ln(市值)`。
  市值 = `close.mul(shares, axis=1)`,shares 静态 ⇒ 市值只随 close 变(严格因果,不引入未来信息)。
  某名字缺 shares(NaN)⇒ 市值 NaN ⇒ size NaN(`cs_zscore` 的 rank 天然排除 NaN,**不猜**)。
- `sector`:one-hot 面板(0/1,常数于时间),**不** z-score(类别水平项,和 market 截距同理——
  常数/类别列 z-score 无意义),在标准化**之后**追加,和 `market_intercept` 同一位置。
- 校验:`size=True` 但 `shares_outstanding is None` ⇒ `ValueError`;`sector=True` 但
  `sector_map is None` ⇒ `ValueError`(能力前置感知,不静默产退化列)。

**输出 key 顺序**:`momentum, short_reversal, volatility, beta, [liquidity], [size], [market], [sector_*]`。

## 向后兼容策略(钉死)

默认 `size=False, sector=False, shares_outstanding=None, sector_map=None` ⇒ `raw` 字典与追加
逻辑完全不触发 ⇒ **逐 key 字节等同**旧输出。测试:`test_size_off_by_default_is_byte_identical`
/ `test_sector_off_by_default_is_byte_identical`(复用 main 上 market_intercept 的钉死模式)。

## 共线性说明(不阻塞)

全套行业哑变量之和 = 全 1 的 market 截距列 ⇒ 同时开 `market_intercept=True` 与 `sector=True`
时设计矩阵秩亏。`FactorModel.fit` 与 e2e 的横截面拟合都用 `np.linalg.lstsq`(最小范数解,秩亏
安全),列空间不变 ⇒ 拟合值/R² 不受影响、不 crash。教科书 Barra 会 drop 一个行业或截距;本仓库
按票据要求三者全保留,由 lstsq 兜底,在此显式记录。size 增加一个真实新方向 ⇒ 横截面 in-sample
R² 单调不降(OLS 加回归元性质)⇒ 验收「持平或更高」数学上必然。

## 数据表:`market_data/reference/us_static_shares_gics.csv`

- 列:`ticker,shares_outstanding,sector,source,as_of`。**static / non-PIT / snapshot**——
  `as_of` 列(快照抓取日)是机器可读的非 PIT 标记(比顶部注释更好——不破坏 `pd.read_csv`);
  用今天的股数套历史,是已知近似(size 的横截面秩序对 shares 的时间漂移不敏感)。`sector`
  用 Yahoo 的 sector 分类(GICS-aligned 的 ~11 类划分,但字面是 Yahoo 口径如 "Technology" /
  "Financial Services",不是 GICS-11 的 "Information Technology" / "Financials"——哑变量只需
  行业*划分*,字面名无关)。
- 覆盖:去幸存者 PIT universe(`market_data/reference/sp500_constituents.csv` 的
  `tickers_in_range`,~1200 名含退市票),非仅 committed 90 名。退市/被 Yahoo 清除的老票
  (如 LEH)→ `shares_outstanding`/`sector` 留空(NaN)+ 脚本日志,**绝不猜**;下游该名字得
  NaN size + 各 sector 哑变量全 0,正是 `style_exposures` 已处理的诚实退化。
- 来源:Yahoo `quoteSummary`(`defaultKeyStatistics.sharesOutstanding` +
  `assetProfile.sector`),经 requests + crumb 流(yfinance 的 curl_cffi 传输在本沙箱 TLS 被
  重置且不走 `HTTPS_PROXY`,故自实现 requests+crumb 流,它走代理)。EODHD `/api/fundamentals`
  在本档 403(SharesStats/GicSector 需升档),故 shares/GICS 走 Yahoo,与 bars 的 EODHD 源分离。
- 幂等脚本:`scripts/seed_us_static_reference.py`(增量补漏:已有行且 shares 或 sector 非空则
  跳过,缺失/空则重拉;每 25 名 checkpoint,可中断续跑;每 200 名重取 crumb)。

## 文件域

改:`src/quant/risk/exposures.py`、`tests/risk/test_risk_exposures.py`、`docs/changelog.md`、
`research/backlog/risk.md`。新增:`scripts/seed_us_static_reference.py`、
`market_data/reference/us_static_shares_gics.csv`、`research/f1_size_industry_e2e.py`、本 spec。
**不碰** `src/quant/backtest/`、`config/markets/`、`src/quant/experiment/`(并行 agent 在改)。

## 验收(已达成)

- ✅ `size=True`/`sector=True` 默认关、旧输出逐 key 字节不变(钉死测试;25 个测试全绿)。
- ✅ size 暴露列出现、sector_* 哑变量列出现;逐日横截面 R² 不回退——**真实全 US PIT universe
  实测抬升**(见下),远超"持平或更高"。
- ✅ lookahead 反例:截断未来数据、历史暴露不变(shares 静态,不引入未来信息)。
- ✅ e2e:老(五风格+截距)vs 新(+size+行业)逐日横截面 R² 中位数对照 + 分布对比图。

### 真实数据实测(`research/f1_size_industry_e2e.py --real`,2026-07-11 带 EODHD key 补齐)

真实 S&P 500 point-in-time universe(`sp500_close_panel`,幸存者无偏 + PIT 遮罩),**801 名**
(12 名缺 bars),bars 走 **EODHD 全复权**,590 名有真实每股股数 + **11 个 GICS-aligned 行业**
(Yahoo `quoteSummary`,`market_data/reference/us_static_shares_gics.csv`),窗口
2010-01-01→2024-12-31,3499 个交易日:

| 设计矩阵 | 逐日横截面 R² 中位数 |
|---|---|
| base(momentum/short_reversal/volatility/beta/liquidity + 市场截距) | **11.02%** |
| + size + 11 行业哑变量 | **24.19%** |
| **抬升** | **+13.17 pp** |

整条 R² 分布右移(不止中位数)。退市名缺 shares/sector 时 base/full **每日钉在同一
valid-name 子集**回归(`_daily_r2_pair`),R² 抬升纯由加列贡献、不掺样本变化。合成变体
(默认,收益结构已知)对照:20% → 53%(+33pp),机制成立。
