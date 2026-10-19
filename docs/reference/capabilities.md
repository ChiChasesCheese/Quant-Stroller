# 能力速查:框架现在能做什么

> 一页看全框架能力:每个模块一句话用途 + 关键公共函数 + 深入链接。配合 [设计哲学与 seam 地图](../architecture/index.md) 看。

## 数据层(`quant.data`)

| 模块 | 用途 | 关键入口 |
|---|---|---|
| `data.base` / `sources/` | 多数据源(yahoo-chart/ccxt/eodhd-eod/eodhd-intraday/cn-stock/cn-futures(`jqdata_futures`,#736)/raw;`yfinance_src` 于 qs-6yyk.1 作为 `yahoo_chart` 的重复实现删除) | `DataSource.fetch_bars` |
| `data.tick` | **Tick/LOB 可选微结构缝**(**非 SoT**;不进默认 ingest)。纸面/录制回放适配器。**tick→bar 聚合**(qs-lve.11):时间(分/秒)/tick/volume bar,输出即**规范 bars 契约**(`[ts,ohlcv]` UTC 升序),两条诚实规则——`drop_partial` 默认不发未完成 bar(live 侧等价于防前视)、无成交的区间**不造**合成 bar | `TickLobSource` / `RecordedTickLobSource` / `fetch_ticks` / `fetch_lob` / `time_bars` / `tick_bars` / `volume_bars` |
| `data.feed` | **已退役**(qs-6yyk.2):零 vendor transport、零 src 消费者。L1 feed handler 归 Nautilus `DataClient`(ADR-0008)原生,不再是自建包 | — |
| `data.registry` | ingest 分派的 backing lookup(**非**第二套公开 API;bars 仅经 yaml→`_SOURCE_BUILDERS`) | `source_for`(由 `ingest` 填充) |
| `data.ingest` | cache-first 取数 + 单轨默认源分派 | `default_source_for` / `load_bars` |
| `data.storage` | 两个日线后端(DuckDB/CSV)+ 日内 `IntradayStore`(parquet),`BarStore` Protocol;旧 `ParquetStore` 与 `quant ingest --parquet` 已于 qs-6yyk.1 删除 | `read_bars` / `write_bars` |
| `data.raw` | EODHD raw 归档的唯一读端(raw 永久留底,adjusted_close) | `raw_bars` / `raw_ohlcv_panels` / `raw_root` |
| `data.crossasset` | **fornax 跨资产 panel loaders**(期货/期权IV/商品/全球股票/FX/加密;**读 npz 的那三个——全球股票/FX/加密——宇宙是 vendor 当前在市快照,不是 PIT 名单**,退市/下架的名字不在 `pairs.txt` 里 ⇒ 幸存者偏差进入任何横截面结果,契约 `pit: false`,见 `NpzMatrixSource`)+ 单合约连续价读端(股指期货 IF/IC/IM 主力连续,`~/dataset/cn_futures/continuous/`,用作 A股市场中性对冲腿)+ **逐合约日线**(`cn_futures_contracts`:`cn_futures/daily/`,2005-01-04 起,剔 8888/9999 拼接、settle = 次日 pre_close、改码 lineage 已串 —— 期限结构/carry 的唯一入口,qs-2ytu.2;`cn_futures_panel` 默认全档案,不再静默截到 2016)+ **会员持仓排名**(交易所每日公布的上榜会员多空持仓,聚成净持仓占比,21.5 年)。归档根经 `cn_ashare.cn_archive_root()` 按调用求值(qs-6yyk.8,原模块级 `DS` 常量 import 时读一次、不可 monkeypatch) | `cn_futures_panel` / `cn_options_iv_panel` / `commodities_panel` / `global_equity_panel` / `fx_panel` / `crypto_panel` / `cn_futures_continuous` / `cn_futures_contracts` / `cn_futures_member_positions` |
| `data.funding` | **加密资金费率数据轴**(Binance Vision 原始 zip 归档,`scripts/funding_archive.py`,30 个永续合约;schema-on-read,Deribit 作对账源;契约 `config/data_contracts/crypto_funding.yaml`) | `load_funding` / `daily_funding_sum` / `annualized_funding` / `reconcile_funding` |
| `data.fundamentals` | **PIT 基本面**(EDGAR companyfacts,as-reported + 备案日) | `EdgarFundamentalSource` / `as_of_panel` / `first_announced` / `load_fundamentals` |
| `data.quality` / `fundamentals.quality` | 数据审计(schema/OHLC/PIT 完整性/staleness) | `audit_bars` / `audit_fundamentals` |
| `data.universe` | 去幸存者偏差 PIT S&P 500 | `sp500_close_panel` |
| `data.liquidity` | 可交易性筛选(滚动 ADV 因果 mask)+ **Amihud 非流动性**(\|return\|/成交额,每名,容量/冲击度量)+ **Roll (1984) 有效价差**(价格变动负序列协方差,滚动 trailing 无前视;协方差非负时按约定为 0) | `dollar_volume` / `liquidity_mask` / `amihud_illiquidity` / `roll_spread` |
| `data.artifacts` | 稳健清洗 + 内容哈希版本化 artifact | `clean_panel` / `build_artifact` |
| `data.macro` | **宏观时序**(收益率曲线/VIX/DXY/信用 + 跨市场参照 + macroflow 流动性/货币轴),源无关,cache-first。默认链是 `structure → EODHD → CBOE → Deribit → Yahoo → flow`(14 个 `MacroSource`,不止 EODHD+Yahoo);**其中三条今天取不到数,见下方「数据源可达性」**。**仓根锚定**:`MacroStore` 的相对 `root` 按 `PROJECT_ROOT` 解析而非进程 cwd,建对象不 mkdir;判决路径(`short_rate_series` → `run_experiment` 的融资费)默认 `offline=`,只读缓存、零联网,标签能区分缓存与网络(qs-e1nu.31) | `load_macro` / `macro_panel` / `MacroStore`(committed `market_data/macro/`) / `short_rate_series` |
| `data.sentiment` | **情绪数据轴**(SentimentStore,cache-first CSV+PIT,五族:调查/期权/广度/资金/新闻) | `load_sentiment` / `SentimentStore` |
| `data.sources.eodhd_intraday_src` + `data.storage.intraday_store` | **日内 bar**(1m/5m/1h,EODHD `/api/intraday`,分块取数)→ 分区 parquet `IntradayStore`(本地 gitignored,R2-ready) | `load_bars(..., source=EODHDIntradaySource(), store=IntradayStore())` / `quant ingest -t 1m` |
| `data.sources.akshare_cn_src` + `data.sources.spliced_cn_src` + `data.cn_splice` | **CN 存量解冻**:AkShare 免费增量(hfq 日线 East-money→Sina 兜底 + 业绩预告→fin_forecast schema)拼接冻结的 jqdata 骨架。**单一 DataSource-级 seam**(消费者透明,禁止研究脚本各自 concat);收益空间标量 rebase → 拼接边界无跳空。两侧按 `ts` 去重后再取 rebase 锚点(qs-e1nu.21:重复的锚点日曾让 `.loc` 回 Series、`float()` 抛 `TypeError`,直穿每一个 CN 消费方);域外 symbol 在本层就抛 `ValueError`,不落进 AkShare 腿的 best-effort `try` 被洗成「增量不可用」。`CN_DATASET` 只经 `cn_ashare.cn_root()` 读一次(qs-6yyk.8,不再各 adapter 重复 `os.environ.get`) | `SplicedCnSource.fetch_bars` / `cn_spliced_close_panel` / `cn_spliced_guidance` |
| `core.clock` | 交易日历/会话:`is_session` + **日内 ppy/会话掩码**;US `extended=True` 含盘前盘后(默认 RTH 字节不变)。`trading_minutes_per_year` 数日历**真实可交易分钟**(含午休/半日市:XNYS 2024=97 740、XSHG=58 080),供日内年化 | `bars_per_year` / `trading_minutes_per_year` / `daily_periods_per_year` / `session_mask` / `is_session(..., extended=)` |
| `core.cadence` | **频率阶梯轴**(qs-lve.12,日→分→秒→tick):一个 config 字段同时驱动 ①live 引擎路径(daily=cron reconcile-tick 不动;分/秒/tick=event-driven `Strategy.on_bar`)②年化因子(**从真实日历导出**;`tick` 无诚实因子→raise)③session 边界(复用 `clock.session_mask`)。优先级 `BookSpec.cadence` > market yaml `cadence:` > `daily` | `Cadence` / `EnginePath` / `CadencePlan.resolve` / `periods_per_year` / `cadence_session_mask` |
| `core.market_structure` | **市场结构层**:把「想要的」权重变成「可成交的」——A 股禁空 / ±10% 涨跌停 / T+1、期权保证金与合约寿命,规则读 `config/markets/<m>.yaml` 的 `trading:`;作 `construct=` 钩子接入,截断闸自动验因果 | `MarketStructure.from_market(m).as_construct()` / `TradeMode` / `compose_constructs` |
| `core.financing` | **净敞口融资费**(qs-be5w,默认计入而非 WARN)+ **逐腿 carry 约定**(qs-kuuy.9,#730):每列按自身资产类别计 carry(`price` / `total_return` / `equity_price` / `commodity_spot` / `excess_return` / `fx_spot`),按日历时间 ACT/365.25 计提;ledger 落 `carry_convention` / `carry_legs` / `carry_credit_ann` | `financing_charge` / `CarryConvention` / `run_experiment(financing_rate=, carry=)` |

### 数据源可达性(实测,不是设计意图)

上表说的是**每个模块能做什么**;这一节说的是**今天能不能取到数**。两者分开是因为它们分开地坏掉:
一个模块可以完好无损,而它读的那个源已经沉默了七年。

最近一次全量普查:**2026-08-30,74 条探针**,报告与逐条判决在
`research/data_recon/REPORT.md`(仓内路径;`mkdocs_hooks/research_reports.py` 只挂载 `research/*.md` 顶层,子目录报告不进站),
可复跑 `uv run python research/data_recon/probe_sources.py`。当时的结论摘要:

| 判决 | n | 值得记住的 |
|---|---:|---|
| ALIVE | 33 | EDGAR / FINRA / CFTC / Ken French / Deribit / OKX / Polymarket / CBOE 波动率指数 |
| AUTH-REJECTED | 21 | **EODHD 23 条路由全线 401,含控制臂 `/eod`** —— key 未随 fornax 换 key 轮换 |
| UNREACHABLE-FROM-CLOUD | 7 | `raw` / jqdata / npz / IB 网关 —— **离机缺席是契约在生效,不是故障** |
| MISSING-DEP | 5 | `openbb` / `akshare` / `pytrends` / `jqdatasdk` / `vollib` 属可选 extra |
| DEAD | 4 | `fred.stlouisfed.org` 与 `alfred.stlouisfed.org` 整机 stall;`CCXTSource`(ccxt 忽略 `HTTPS_PROXY`) |
| ALIVE-BUT-STALE | 1 | CBOE `totalpc.csv` 答 200 而末行是 2019-10-04 —— **200 不是活性证明** |

三条要点会反复咬人:

- **默认 bars 通路离机取不到**。八个 market 里七个的 `data.source` 指向 `raw`(fornax)、`jqdata` /
  `jqdata_futures`(fornax)或 `ccxt`;只有 `polymarket.binary` 在任何机器上都能取。这是 ADR-0002 的设计,
  不是缺口 —— 但它意味着**横截面研究只能在 fornax 上跑**。
- **静默降级是这一层的主要失败模式**,不是崩溃。`FredCsvMacroSource` / `AlfredVintageSource`
  取不到就 log 一句退成空,调用方拿到一张**列更少但看起来完全正常**的面板;CBOE 那条则是
  schema 合法、单调、无 NaN 的**七年陈数据**。凡是新接的源,先问「它坏掉时长什么样」。
- **凭据被拒 ≠ 套餐不覆盖**。EODHD 对 401(key 被拒)/403(套餐不含此路由)/404(路由不存在)
  答得不一样,归因要照着分。

## 信号工程(`quant.alpha` / `quant.model` / `quant.macro`)

| 模块 | 用途 | 关键入口 |
|---|---|---|
| `alpha.features` | **深 Feature 模块** —— 横截面变换,因果内建 | `cs_zscore` / `cs_rank` / `neutralize` / `winsorize` / `lag` |
| `alpha.breadth` | **主动管理基本定律**(Grinold-Kahn `IR = TC·IC·√Breadth`)—— 把"多个弱、低相关信号"的广度哲学量化:IC=预测力、Breadth=独立下注数、TC=约束后还剩多少 ideal 组合(实现效率) | `information_coefficient` / `transfer_coefficient` / `fundamental_law` |
| `alpha.forecast` | **Grinold 预测精化**("alpha = vol · IC · score"):把原始信号变成可喂给优化器的预期收益 —— 信号→预测→组合的桥(IC=0 则视图为平) | `grinold_forecast` |
| `alpha.orthogonalize` | **信号正交化**(组合前去相关,免重复下注同一笔):对称(Löwdin/ZCA,顺序无关、最贴近原信号)+ Gram-Schmidt(逐个残差化,顺序相关)。区别于 `correlation_penalty`(只降权,不变换信号本身) | `symmetric_orthogonalize` / `gram_schmidt_orthogonalize` |
| `alpha.decay` | **alpha 衰减估计**:OU/AR(1) 半衰期(信号自身持久度,`mean_reversion_speed`=`-ln(rho)` 正是 G-P 要的 `phi`)+ **IC 衰减曲线**(预测力随持有期 h 的衰减 → 自然持有期),区别于信号自相关 | `half_life` / `mean_reversion_speed` / `ic_decay_profile` |
| `alpha.fundamental_cn` / `alpha.fundamental_us` | **基本面因子库**(#703,JKP 分类):A 股 73 个(jqdata,`pubDate` asof + 单季化 + TTM + 过期剔除一处收口);US 侧复用同一 `FundamentalPanels` 接 EDGAR 记录。不做按回测挑因子(选择要计费) | `fundamental_cn_specs.all_specs` / `compute_all` / `FundamentalPanels` / `build_us_panels` |
| `model.combine` | 把多个特征 OOS-因果组合成一个分数(横截面) | `equal_weight` / `ic_weight` / `rolling_ridge` |
| `macro.indicators` | **宏观指标**(时序、因果),可复用为风险/条件 feature | `term_spread` / `variance_risk_premium` / `credit_spread_proxy` / `macro_risk_state` / `macro_vol_forecast` |

## 组合与风险(`quant.portfolio`)

| 模块 | 用途 | 关键入口 |
|---|---|---|
| `portfolio.core` | 权重→**逐笔交易清单**(纯变换;`portfolio ↛ backtest`,qs-2ql) | `trades_from_weights` |
| `portfolio.covariance` | 协方差估计:样本 / **Ledoit-Wolf 收缩** / **因子模型结构化**(Barra 式 `Σ=B·Σ_F·B'+D`,低秩因子+对角特异风险,name≈obs 时远比样本协方差良态) | `sample_cov` / `ledoit_wolf_cov` / `factor_model_covariance` / `portfolio_vol` |
| `portfolio.construction` | 权重构造 + **bounded-regression alpha blend** + **HRP** + **前沿组合**(全局最小方差 `Σ⁻¹1`、最大分散 `Σ⁻¹σ`,均不需收益预测)+ **风险预算**(Roncalli,risk parity 的一般化:RC_i ∝ 给定预算) | `vol_target` / `risk_parity` / `risk_budget` / `mean_variance` / `minimum_variance` / `maximum_diversification` / `hierarchical_risk_parity` / `turnover_blend` / `cap_weights` / `bounded_max_sharpe` / `rolling_alpha_blend` |
| `portfolio.black_litterman` | **Black-Litterman**:用市场均衡先验(反向优化 `Π=δΣw`)+ 主动观点(`P/Q/Ω`)贝叶斯融合出后验预期收益,再喂优化器。无观点→先验;确定观点→观点精确成立 | `implied_equilibrium_returns` / `black_litterman` |
| `portfolio.allocation` | **中央两层风控 + 动态资金分配(pod book)**:每 pod 回撤止损(`relock` 换 pod)+ 按夏普分配 + 去相关 + 每 pod/全书封顶 | `allocate` / `PodRiskLimits` / `pod_stopout` / `rolling_sharpe_weights` / `correlation_penalty` / `cap_gross` |
| `portfolio.kelly` | **增长最优(Kelly)杠杆**:`f* = Σ⁻¹μ`,最大化对数增长;分数 Kelly 用增长换回撤(半 Kelly 保 75% 增长、1/4 方差),过度下注反而降增长——满 Kelly 是峰不是底。还报可达对数增长率本身 | `kelly_fraction` / `kelly_weights` / `kelly_growth_rate` |
| `portfolio.factor_risk` | **因子/beta 中和** + 多因子风险分解 + 整书归因 + **硬中性 `B'w=0`** + **暴露预算帽 `|B'w|≤c`**(`factor_budget_cap` / `factor_budget`) | `rolling_beta` / `beta_hedge` / `factor_exposures` / `fit_factor_risk_model` / `factor_risk_decomposition` / `factor_neutralize` / `factor_budget_cap` |
| `risk.optimize` / `risk.robust` | **换手约束 MV**(QP · `constrained_mean_variance`)+ **mean-CVaR**(Rockafellar-Uryasev · `mean_cvar_portfolio`) | `constrained_mean_variance` / `mean_cvar_portfolio` |
| `portfolio.construction`(风险分解+分散度) | **风险贡献分解**(每仓位占组合方差%,加总=1)+ **分散度量化**("分散才是产品":有效独立下注数 + 分散比率) | `risk_contributions` / `effective_number_of_bets` / `diversification_ratio` |
| `portfolio.risk_metrics` | **VaR / 期望损失(ES/CVaR)**(pod 与全书层潜在亏损度量,历史法、可滚动因果) | `value_at_risk` / `expected_shortfall` |
| `portfolio.sizing` | 仓位/敞口约束(freqtrade stake/max_open_trades 等价) | `cap_position` / `cap_gross` / `scale_to_gross` / `max_positions` / `lot_allocate` |
| `macro.overlay` | **宏观仓位层**:risk-off 降险 gate / **前瞻式 vol target**(实测胜反应式) | `MacroRegimeOverlay` / `MacroVolTarget` |

> 上面的构造器/sizing(含 `macro.overlay`)都可直接作为 `run_experiment(..., construct=...)` 钩子使用,与 signal 复合后**截断闸门自动验因果**。宏观结论:**用于仓位 sizing(`MacroVolTarget`),不用于牛熊收益择时** —— 见 `research/macro_indicators.md`。

## 回测与评估(`quant.backtest`)

| 模块 | 用途 | 关键入口 |
|---|---|---|
| `backtest`(包) | **正典两引擎的统一入口**:`engine_for("research")`→VectorEngine、`engine_for("e2e")`→NautilusEngine | `engine_for` / `BacktestEngine` Protocol |
| `backtest.engine` | **向量化研究引擎 + 闸门家**(run_experiment 默认);`VectorEngine(session_aware=True)` = 日内(切隔夜跳空,吸收了原 IntradaySessionEngine);换手对**跨折结转的账本**计量 —— 第 1 折从现金建仓、后续折按上一折收盘仓位换手,**没有免费入场**(qs-pbbj) | `VectorEngine` / `session_returns` |
| `backtest.metrics` | 收益/风险/回撤指标 + **Ulcer 指数**(回撤"深度×持续时间"RMS,比单点 maxdd 更贴合按回撤止损的风控)+ **Martin 比率**(CAGR/Ulcer,Calmar 的全路径版) | `compute_metrics`(sharpe/sortino/calmar/cagr/maxdd/duration/best-worst-day)/ `ulcer_index` / `martin_ratio` |
| `backtest.trades` | 交易质量指标 + **交易序列 Monte Carlo 报告层**(circular block-bootstrap → 回撤分位/破产概率;非闸门);再导出 `portfolio.core.trades_from_weights` | `trade_stats` / `monte_carlo_trade_paths` / `experiment.report.monte_carlo_section` / `trades_from_weights`(re-export) |
| `backtest.costs` | **CostModel 缝**(Protocol + FlatCost/PanelCost/ExecutionStyleCost + 工厂; `run_experiment(cost_model=)`; HTB/borrow 轴预留)。`profile_cost()` 接 `core.cost_model.cost_profile` 的 **cadence 轴**(默认 `"daily"`;`cadence="minute"` 读分钟档,qs-uci7);Corwin-Schultz+冲击面板走 `PanelCost(realistic_cost_bps(...))`(qs-6yyk.10 把 `ProfileCost`/`RealisticCost` 折叠进工厂,`ExecutionStyleCost` 保留)| `CostModel` / `FlatCost` / `PanelCost` / `ExecutionStyleCost` / `realistic_cost_bps` / `profile_cost(cadence=)` |
| `backtest.turnover` | **成本拖累**(容量/衰减权衡的成本侧):按实际成交名义额年化的回撤拖累(= 2·单边换手·成本;`portfolio_turnover` 零调用已退役,qs-6yyk.10)。配 `alpha.decay.ic_decay_profile` 权衡"快信号多赚 vs 多换手多花" | `cost_drag` |
| `execution.optimal_execution` | **最优执行调度**(Almgren-Chriss):大单按"冲击 vs 时机风险"均值方差最优拆分,风险中性→TWAP、风险厌恶→前置 | `optimal_execution_trajectory` / `ExecutionSchedule` |
| `portfolio.dynamic_trading` | **Garleanu-Pedersen 动态交易**(JF 2013):成本感知的「瞄准目标前方 + 部分成交」——单资产闭式 + **多资产矩阵 Riccati**;aim 按 alpha 衰减给持久信号更多权重。是 `turnover_blend` 的有原则版本 | `gp_trade_rate` / `gp_aim_scale` / `gp_position_path` / `gp_trade_matrix` / `gp_aim_matrix` |
| `backtest.regime` | 分时段绩效(GFC/COVID/2022-hike)+ **压力测试电池**(每危机窗口叠加 VaR/ES 尾部风险) | `regime_breakdown` / `worst_regime` / `stress_report` |
| `risk.crisis_cost` | **危机成本压力档**(报表非闸门):点差乘数平静 1×/警戒 3×/危机 10× × 因果 `macro_risk_off_score`,重估 promoted book 换手拖累 | `crisis_cost_stress_report` / `crisis_spread_multiplier` / `CRISIS_SPREAD_MULTIPLIERS` |
| `backtest.benchmark` | 基准相对(alpha/beta/IR/market change) | `relative_summary` |
| `backtest.report` | **freqtrade 风格** summary 报表 | `format_report` |
| `strategy.exits` | **声明式出场管理**(freqtrade 同款 minimal_roi 时间止盈表 + stoploss + trailing + 卖信号),纯模拟器,首个触发胜、因果 | `ExitPolicy` / `simulate_exits` |
| `research/exit_backtest.py` | 出场管理回测(逐笔 + win率/PF/回撤)+ **多标的 per-symbol 独立生命周期**聚合(freqtrade pairlist 模型);研究脚本层,只 `research/ichiV1_port.py` 用(qs-6yyk.10 自 `backtest/` 迁出) | `backtest_with_exits` / `run_universe` |
| `[ta]` extra(可选) | 指标库(TA-Lib + freqtrade `technical`),用于移植 freqtrade 策略(Ichimoku/EMA/ATR/HA);需 `brew install ta-lib` | `import talib` / `technical.indicators` |
| `backtest.nautilus_engine`(`[nautilus]` extra) | **事件驱动保真闸**(NautilusTrader):把信号过真实撮合/滑点/佣金,逐笔 fills + bar 收盘重建 MTM 权益。与向量化闸门构成"双闸:统计真 AND 执行真"。limit replay(`order_type="limit"` + `prob_fill_on_limit` + `limit_offset_bps`)接线 `FillModel`,resting 不成交是诚实路径,过期信号的 GTC 挂单在 exit 时撤单。`signal_source=`(`precompute` 默认 / `incremental`):`incremental` 在第 k 根 bar 只让策略看 `bars[:k+1]`——live `TradingNode` 的截断语义,对因果策略与 precompute 逐笔一致(**backtest-live parity**,qs-lve.7;详 `research/nautilus_live_spike.md`)。event-native 策略(实现 `Strategy.on_bar`,qs-lve.9)在 `incremental` 下由引擎逐根调 `on_bar`(有状态、不重算全史),与其批 `signals` 孪生逐笔一致。旁接 `LatencyModel`(`latency_model_base_nanos=`,默认 0 = 不挂任何延迟对象,daily golden 零变化;分钟档 book 可传实测往返延迟,qs-uci7)。`_instrument_for` 的 us.stock/cn.stock/cn.futures 分支从 `instrument_spec(market)` 建真实 `Equity`(cn.futures = CFFEX 单合约,按指数单位全额资金持有,lot 200 = 一手,qs-2ytu.4)(price_increment/lot_size 不再是市场盲的 `TestInstrumentProvider` 夹具默认值)——但 nautilus-trader 1.221.0 的 `Instrument.make_qty` 只按 size_increment 的**小数精度**取整、从不按整数倍量化,所以 lot 强制仍 100% 是 Python 侧 `target_shares` 的活,Nautilus 侧字段是正确但装饰性的元数据(qs-30mv)。函数体内残留的 7 处 `nautilus_trader` 惰性
import(jao4/#575 清单遗漏)已提到模块顶层(qs-6y5a,纯形态迁移,零行为改动)| `NautilusEngine(signal_source=, latency_model_base_nanos=).run(bars, strategy)` |
| `backtest.book_engine`(`[nautilus]` extra,2026-07-10;风控裁决 qs-snpp,2026-07-29) | **整书事件引擎**:整个权重面板一次过 Nautilus——共享 $0.5M MARGIN 账户、NAV 定仓、lot 整手、涨跌停封锁、fills/skipped/constraints 审计。风控归属两裁:IB TradingNode 壳的 venue 名义帽(`$125k` fat-finger)显式豁免(venue-specific,不焊进 market-agnostic 闸);本仓 `RiskManager` 的 `max_position_pct`/`max_gross_exposure` 改为可选接入(`risk=`,默认 `None` 不变行为,拒单记 `skipped.reason="risk_denied"`)——经结构化 `RiskGate` Protocol,不直接 import `RiskManager`(避免 `quant.backtest`↔`quant.execution` 兄弟包环;该 Protocol 解环惯用法在本仓的四处出现已汇总进 `CONTEXT.md`「工程惯用法」一节,qs-08jf)。**每单最低佣金**(qs-qhxw,#745):每个订单收 `max(min_fee, rate × 订单金额)`(`fill_commission`,`min_fee` 默认读 yaml `fees.min_fee`)。**股数空间下单规则**(qs-2ytu.10):`order_rule=OrderRule(min_ticket, band_lots)` 跳过小额/±b 手的调仓;`share_ledger` 是收盘成交孪生,`share_ledger_construct` 把它接进研究闸。**每次再平衡一个 NAV**(qs-2ytu.18):同一时间戳的所有名字按该时刻收盘价估值的同一个冻结 NAV 定仓(与孪生一致,不再逐 bar 重算) | `BookNautilusEngine.run(weights, bars_by_code, market=, risk=)`;`BookNautilusEngine(min_fee=, order_rule=)`;`share_ledger` / `share_ledger_construct`;`market=` 可为逐列映射 `{code: market}`(混合市场书,如 cn.futures IC + cn.stock ETF,各列按各自 yaml 的整手/费率/结构,qs-k2rm) |

## 实验框架 —— 反自欺的核心(`quant.experiment`)

| 模块 | 用途 | 关键入口 |
|---|---|---|
| `experiment.harness` | **强制 chokepoint** + 闸门组(数据质量 / 截断 / trade_mode / 计分覆盖 / Deflated Sharpe / 拥挤 / realized-beta / 融资披露 等,ledger `gate_*` 列)+ construct 钩子 + 可换引擎;可选 **滚动重估**(`reestimate=`) | `run_experiment` |
| `experiment.gates` | 截断(前瞻)/ 数据质量 / **Deflated Sharpe** / 拥挤 / 计分覆盖 / trade_mode / realized-beta / overlay 净增益 | `truncation_invariance_gate` / `deflated_sharpe_gate` / `scoring_coverage_gate` / `realized_beta_gate` / `crowding_warn` |
| `experiment.splits` | purged + embargo 交叉验证(单条 walk-forward,SoT 在 `core.research`,此处 re-export)+ **CPCV 组合式 purged CV**(`C(N,k)` 切分 → `C(N-1,k-1)` 条回测路径分布,喂 PBO/DSR) | `purged_embargo_split` / `combinatorial_purged_split` / `n_backtest_paths` |
| `experiment.walk_forward` | **滚动重估 WF**(qs-rp0):逐 purged 训练窗选参、OOS 拼接、`param_drift` 曲线 | `reestimate_oos_returns` / `select_params` |
| `experiment.stats` | DSR 底层统计 + **反推门槛三条腿**(给定其余两轴反解第三轴:过闸需多少 Sharpe / 一个 Sharpe 能扛几次试错 / 试 N 次后需多少年回测)+ **Harvey-Liu Sharpe 折价**(逐检验 Bonferroni p 校正,非线性折价) | `probabilistic_sharpe_ratio` / `expected_max_sharpe` / `breakeven_sharpe` / `max_trials` / `minimum_backtest_length` / `haircut_sharpe` |
| `experiment.search` | 带 DSR 纪律的参数搜索(`n_trials = 网格大小`,机械计入多重检验) | `sweep` / `best` |
| `experiment.ledger` | 跨运行记忆(每个实验的 verdict 落盘,拥挤闸门读它)+ **未提升计费检测**(qs-rl86:scratch/pod ledger 里 canonical 从未见过的行 —— 漏 promote 是**静默**少收费,后来者读到 prior=0 会拿到建立在过低闸上的 PASS;只看得见运行所在机器的 ledger) | `record` / `load_ledger` / `unpromoted_charges` / `quant check-ledger-charges` / `unreviewable_passes`(qs-tuyo:PASS 但闸没跑过 —— 无对照 / 无跨度 / 低于绝对下限 0.3;记分板 `unreviewable` 列。live ledger 15 条 PASS 里 13 条中招)/ `pod_verdicts_without_ledger`(qs-pfpf:pod 出了判决却追不到 ledger —— **唯一在云端 CI 也成立**的一道,因为 pod ledger 在 fornax 而 results JSON 是提交的;存量走只能变短的 `LEGACY_UNCHARGED_PODS`)/ `candidate_rows`(qs-e1nu.23:哪些行可以代表一个方向的**成果** —— `arm` 空 = 未申报,既不是 control 也不是候选;记分板 / staged 报告 / 因子目录三个投影同读这一条判据,没有候选的 family 读作 `UNDECLARED` 而 `n_runs`/`cum_trials` 一分不少)/ `load_ledger(..., tolerate_unreadable=)`(默认 **False = 抛**:少读一行 = 少收一次 trial 费;只有展示面显式 opt-in 降级并 `LedgerReadDegraded` 点名丢掉的文件) |
| `experiment.promotion` | **双闸晋级**(研究 AND 执行,`true AND true`)+ **诚实前置闸默认开**(`require_honesty=True`:研究幸存者先过 `honesty_report` 才掏钱跑 e2e;显式 `False` 可关)+ **BookCandidate** 走 `book_e2e_check`/`BookNautilusEngine`(单标的路径不变) | `promote` / `Candidate` / `BookCandidate` / `confirmed` |
| `experiment.book` | **把统计关卡用在整本 pod book 上**:allocate → Deflated-Sharpe + 分散度闸门 → PASS/REJECT(带分配审计) | `gate_book` / `BookResult` / `book_diversification_gate` |
| `experiment.alpha_league`(G2.5 / qs-1yp.7) | **内部 Alpha League**:vault meta 信号目录 → 相关矩阵 → 一键喂 `ensemble_signals` / `gate_book`(低相关过滤) | `signal_catalog` / `strategy_corr_matrix` / `feed_ensemble` / `feed_gate_book` |
| `experiment.book_e2e`(2026-07-10) | **组合级执行闸(唯一)**:向量书 vs 整书事件回测的年化 CAGR gap 一个数 + verdict(取代已删的抽样代理 sampled_e2e) | `book_e2e_check` / `BookE2E`(`market=` 同样接受逐列映射,qs-k2rm;**币种闸** qs-2ytu.26:列的报价币种 = `currency=` 或 yaml `trading.currency`,≠ 账户币种 `account_currency` 即拒,除非显式 `fx_translated=True`) |
| `experiment.reconcile` | **实盘 vs 纸面对账**(tracking error / 成本拖累 drift / Sharpe 衰减 / 命中率) | `reconcile` / `ReconcileResult` |
| `experiment.decay_monitor` | **衰减侧车**(2026-07-18;qs-1yp.2 告警通道):`DefaultDecayMonitor`(原 `DecayMonitor` Protocol 已于 qs-6yyk.3 并入)+ `alert_decay_sink`(JSONL 全量 + 超阈 notify);daily patrol 常开 `promoted-decay`;desk 健康条读 `decay_alerts.jsonl` | `DefaultDecayMonitor` / `alert_decay_sink` / `scheduler.flows.daily.evaluate_promoted_decay` |
| `experiment.desk_projection` | **研究台只读投影**(2026-07-20):收拢 decay/routine JSONL + ledger → 健康条 / DecayEvidence / ReportCard;web/desk 只依赖 `FileDeskProjection`(`DeskProjection` Protocol 已于 qs-6yyk.3 并入唯一适配器) | `FileDeskProjection` |
| `experiment.alpha_queue` | **数据无关测试队列**:`AlphaDef` → resolve providers → `run_experiment` → ledger;批 `n_trials` 诚实;`run_queue(n_jobs>1)`(qs-u201)把 `run_experiment` 的段 A(OOS 收益+非账本闸)丢进 worker 池,段 B(family_history 计费+DSR 闸+落账)在主进程按队列序串行——同 family 批次并行也不再少计 | `run_alpha` / `run_queue` |
| `experiment.jungle_autoloop` | **Jungle 无人值守环**(2026-07-20 / G2.2):proposer → `run_queue` → ledger → REJECT 变异再提;可 `--dry-run`;不绕过闸门 | `run_autoloop` / `quant jungle-autoloop` |
| `data.reconcile` | **跨源对账引擎**(2026-07-19):canonical × N 独立 corroborator;warehouse monitor 交叉验证节 | `reconcile_domain` / `cross_source_reconcile` |
| `execution.engine`(qs-6b3,2026-07-21) | **实盘手数/成本闸(强制)**:`LiveEngine.tick` 的每次 target 按 `instrument_spec(market).lot_size` 取整(与 `backtest.book_engine` 共享 `target_shares`,不再各写一份),每笔成交按市场 `cost_profile` 经 `PaperBroker.charge_fee` 扣佣金/印花税——默认强制,唯一旁路是显式 `fee_bps=` | `LiveEngine.tick(..., scenario=, fee_bps=)` |
| `execution.heartbeat` / `execution.trade_db` | **实盘外环**:while/cron 心跳调 `LiveEngine.tick` + sqlite 成交账本(幂等);非第二套 OMS。`orders`/`order_lifecycle` 各带可空 `book` 列(qs-offm,2026-07-29):`record`/`record_submit` 的可选 `book=` 落列(幂等重放用 COALESCE 保留先记录的归属),旧 DB 文件在 `TradeDB.__init__` 走一次性 `ALTER TABLE` 迁移;`daily.py::_run_book_path` 传 `book=BookSpec.name`,`BrokerRouter.flatten_all(trade_db=...)` 的平仓单落 `book="kill"` | `LiveHeartbeat.run_once` / `run` / `TradeDB.record` / `TradeDB.book_of` |
| `execution.positions`(qs-lve.14,2026-07-27;**retired qs-6yyk.16**,2026-08-17) | **已退休**:0 生产构造点(审计 T3/T4,`rg 'PositionKeeper\(\|LivePositionMonitor\(' src` 只命中 docstring),唯一消费者是它自己的测试 + 两条拿 `PositionState.apply` 当均价/反手参照实现的 bug 探针。均价/反手数学收敛进 `quant.broker._position_math.apply_fill`(两个 paper broker 共用);持仓 SoT = broker 账本 + Nautilus `Position`(ADR-0010)——常驻 mark-to-market/已实现拆分/reconcile→ledger 未迁移,是**退休**不是**搬家** | `quant.broker._position_math.apply_fill` |
| `papertrack` | **前推纸面轨迹**:promoted book 过 LiveEngine,幂等重放 + 对账。US `us_diversified`/`overnight_etf` + CN `cn_pead_neutral`。可选 `BookSpec.wallets`(`WalletsConfig` / yaml)在 tick 前 compose `Wallets.size_targets`(只收缩、不杠杆放大)。`BookSpec.cadence`(qs-lve.12)选频率档,`run_track` 是**日频** reconcile-tick 重放——非 daily book 直接 `NotImplementedError` 而不是错年化 | `run_track` / `BookSpec` / `BookSpec.cadence_plan` / `WalletsConfig` / `cn_pead_neutral_book` |
| `execution.router`(qs-nl2f,2026-07-29) | **跨 broker 聚合 kill 入口**:`cancel_all()` 遍历每个已配置 broker 的 `open_orders()`(不依赖进程内 `_order_broker`,重启/新进程也能发现挂单)逐笔撤;`flatten_all()` 先撤单再复用 `RiskManager.flatten_orders()` 对持仓所在 broker 直接提交 reduce-only 市价单,**绕开 `RiskManager.check`/`LiveEngine`**(出场闸永远敞开,qs-cyre)。两者都是**尽力而为的 python 循环,非原子跨 venue 事务**——一 broker 出错不挡其余,逐单成功/失败结构化报出(`BrokerActionResult`)。Nautilus TradingNode/IBKR 壳是独立进程/message-bus,够不到,`quant kill` 报告里显式列为未覆盖 venue | `BrokerRouter.cancel_all` / `BrokerRouter.flatten_all` / `execution.broker_factory.build_kill_router` |

`run_experiment` 现在把全部诊断放进 `ExperimentResult.detail`:`max_dd` / `metrics`(完整指标)/ `trades`(交易质量)/ `family` / **`oos_returns`**(可直接喂给 regime/benchmark 分析)/ `turnover_ann` / `financing`(含逐腿 carry)/ `folds`(qs-shaj)。

## 接口

| 入口 | 用途 |
|---|---|
| `quant.cli` + 各包 `commands.py::register`(qs-e1nu.11) | **CLI 怎么装起来的**:`cli.py` 只是加载器(`COMMAND_MODULES` 一包一行,形状同 `quant.web.app` 的 `include_router`),下面每一条命令都住在**拥有它的包**里——`quant.data.commands` / `quant.experiment.commands` / …。加新命令零 `cli.py` 改动;注册**按需触发**,所以 `import quant.cli` 不拉 duckdb/pandas。整张 `--help`(44 屏)由 `tests/cli/golden/cli_help.txt` 逐字节钉住 |
| `quant macroflow refresh / train / report` | **全球流动性轴**:32 个免费无 key 宏观序列(Fed 净流动性、美欧中日 M1-M2、SOFR/IORB、MOVE、稳定币、OKX OI、Polymarket FOMC 概率)进 `market_data/macro`;40 个因果特征 × 7 个前瞻目标 × ridge/pcr/pls/LightGBM/MLP;默认 **CPCV**(`quant.experiment.cpcv_learn`,C(N−1,k−1) 条 OOS 路径 + 跨学习器 PBO,de Prado uniqueness 权重)、`--protocol yearly` 为对照。判决:收益侧 REJECT(PBO 0.8–1.0),只有波动率对照活着(#709, #711) |
| `quant ingest / backtest / symbols / scout / experiment / book / openbb` | CLI(`quant experiment` 跑 chokepoint;`quant book` 在 committed 数据上跑 Citadel 式 pod book → gate_book 判决;`quant openbb probe` = OpenBB 发现面,见 [OpenBB 接入](../deep/openbb-integration.md)) |
| `quant replay-decisions --book <name> --against golden\|文件` | `BOOK_REGISTRY` 决策序列 replay + 比对(`quant.experiment.replay_decisions`,qs-x8s7):同 spec+同面板重放,默认精确相等,分歧非零退出并打印第一处分歧——qs-jao4/qs-wnok/qs-df69 执行层重构的验收判据 |
| `quant shadow-diff --shadow <jsonl> --replay <jsonl>` | shadow 并跑(`quant.strategy.shadow_recorder.ShadowRecorder`,qs-x7u0):新旧路径同消费实时流,shadow 只记录不下单(`_rebalance`/`_market` 结构性替换,不是运行时判断);`quant.experiment.replay_decisions.diff_shadow_replay` 按 `(moment_utc, mark_field)` 键比对(默认 `weight_atol=1e-9`,与 x8s7 的 `atol=0` 是两类比对——跨环境一致性观察,非同路径重构等价),报分歧率,**从不非零退出**,人读判断;`quant.papertrack.shadow.build_shadow_node` 是并跑组装(`build_sandbox_node(live_strategies=...)`),真连接见其模块文档的手动 runbook |
| `quant jungle-autoloop` | Jungle cron:`proposer → run_queue → mutate`(可 `--dry-run`;`--n-jobs` 透传 loky 并行档位,默认 1);见 [Alpha-Jungle](../ideas/alpha-jungle-llm-mcts.md) |
| `quant kill`(qs-nl2f) | 独立 kill switch:`--cancel-only`(默认)/`--flatten`(平仓,需 `--yes`)/`--json`;不依赖 Prefect/`daily_flow`/`LiveEngine` 心跳,卡死的 scheduler 进程杀不掉这条命令能跑;逐 broker 人类可读报告,任何失败非零退出;报告总列出 Nautilus TradingNode/IBKR 为未覆盖 venue。可选 `--trade-db-path`(qs-offm)把 `--flatten` 的平仓单落进该 TradeDB,`book="kill"`;cancel-only 不产新单,忽略该选项 |
| `data.openbb` | OpenBB ODP 薄 facade(`OpenBBSource` / macro·fundamental 桥 / `raw/openbb` archive);永不默认 SoT |
| `quant allweather` | 全天候因子择时书:标准化因子库(US/CN/CNIDX/FX/CRYPTO 一个 store)→ 三层收缩择时 → OOS 证据 + λ 风控仪表盘(stable/unstable/pinned_max)+ 可部署目标书(gross=1;`--json`/`--exclude`) |
| `quant scout-harvest / triage-queue / triage-run / triage-apply / triage-reconcile` | scout 想法漏斗(ADR-0005):raw idea 事件日志 → agent 复审 → accept 建 bd 票(优先级由 agent 判定)/ reject 归档留痕;`triage-run` 定时消费 queue → 确定性 rubric(`quant.scout.rubric`,零网络可测)→ apply,bd actor `scout-triage:<reviewer>`;`scout-harvest --include-video` 把 catalog 新增视频也送进同一 triage 队列(逐频道先经 `record_fn` 落 raw 再推进 catalog 去重,崩溃窗口内不丢线索);`triage-queue` 为 `--json/--text` 成对开关(默认 JSON,qs-94of);`triage-reconcile` 回灌历史 `.md` fallback accept 到 bd sidecar 映射(损坏 sidecar 视同缺席并原子重写,不再永久卡死) |
| `python -m quant.review sync / inbox / plan / rubric / merge-gate / check-guard` | Cloud Review 闭环(`quant.review`,唯一前门 —— qs-6yyk.4 删了转发用的 click 层):拉取 Bugbot/人类/CI → inbox + ActionPlan;新模块结构闸;`merge-gate`=本仓 CI 绿即可合并(Bugbot 永不挡);`check-guard`=预期 check-suite(默认 `lint · type · test`)超时未出现则告警,区分 never-dispatched/pending/conflicting(qs-cdk7)。见 [Cloud Review 闭环](../guides/cloud-review-loop.md) |
| `quant warehouse-report / data-contracts` | 动态数据仓库监控(`quant.data.warehouse_report`):契约表 + 可达性 + fornax 库存×市场 + 新鲜度 + **交叉验证**(`--cross-validation` 接 `quant.data.reconcile` 多源对账),从活数据源生成 `docs/deep/data-warehouse.md`;web `GET /api/reports/warehouse` |
| `quant eodhd-health` | data warehouse 治理的 cron 半边(`quant.data.archive_health`):按契约审计归档器 `_state` 的新鲜度/完整性/覆盖漂移 + failures,`--apply-repairs` 做幂等修复(删坏 parquet+清 done key 重抓)。摄取归 orchestrator 长跑 |
| `quant.reports`(qs-zadr,2026-08-02) | **每个前端唯一的数字来源**:CLI 与 web 后端都是薄渲染壳(Streamlit 面板已随 qs-6yyk 收缩退役),`factor_lab`(F1/F3/F4/F5)与 `ensemble_lab`(F2)产出全部数值。`factor_lab` 的 `exposures` **可注入** —— CLI 传 `market_exposures("us.stock", …)`(真实市值 + 行业,#202),web 默认 style-only,两者共用同一条计算链而不互相降级。此前 `cli.factor_report` 内联重写了约 110 行并已与 web 分叉,「这个数字从哪来」有两个答案 | `reports.factor_lab` / `reports.ensemble_lab` |
| `uvicorn quant.web.app:app` + `cd frontend && npm run dev` | **Web 控制台(唯一看板)**:研究台中栏(`/reports/desk` — DecayReport 三字段 + 24h `decay`/`routine` 健康条 + ReportCard)/研究 OS 漏斗(`/reports/research-os` — triage 队列深度 + jungle/`aq_*` 最近跑 + promote 漏斗计数;**只读**,不调用 `promote`/`triage-apply`/`run_queue`)/行情回测与数据健康/因子风险实验室/因子库/Scout 洞见(`load_insights` 读 `research/insights/items/` + legacy 日文件;**只读**——curated `next_action` 与已建 `ticket_id` 展示,建票只走 agent/CLI 的 triage 漏斗)/信号集成优化器/研究记分板/宏观层/**全球流动性**(`/reports/macroflow` — 流动性特征多选图 + 样本外指标矩阵(波动率对照行单独标记) + 最新读数,60 秒轮询;快照来自 `quant macroflow train`)/研究结论/更新日志 + 数据工作台(Perspective)/K 线(klinecharts)/架构页(迁移前的 Streamlit legacy 备用界面已在 qs-6yyk.6 删除) |
| `scripts/pod_fleet.sh` / `scripts/fleet_tick.sh` + `research/fleet/` | **Alpha 研究舰队**:`pod_fleet.sh deploy\|run\|status\|wait\|collect\|all` 把 `research/pods/<pod>/eval.py` 推到 fornax 跑、回收 `results.json`;`fleet_tick.sh` 是 PM 的一次 headless tick(锁 + 同步代码/票/canonical ledger + 禁全部 MCP 启 Claude),状态机见 `research/fleet/CHARTER.md`,流水在 `research/fleet/LOG.md` |
| `quant.scout` | 实时 arXiv/GitHub 思路采集 |
| `quant.scout.triage` | 想法漏斗:raw idea 事件日志 + agent 复审 → bd 票/reject(ADR-0005) |
| `quant.review` | PR 评审回流任意 coding agent(Bugbot ↔ Cloud/本地/fornax) |

## 一句话定位

**和 freqtrade 等主流相比**:我们在执行成熟度上更薄,但在**研究纪律**(反前瞻闸门、Deflated Sharpe 多重检验、PIT 基本面、purged OOS、跨运行 ledger、纪律化参数搜索)上更强 —— 详见 [和主流框架的差异](../architecture/vs-mainstream.md)。**一个让你没法骗自己的研究框架。**

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 入职](../engineer/index.md) · [1 · 设计哲学](../architecture/index.md) |
| 下游 | [实验框架 API](experiment-framework.md) · [API reference](api.md) |
| 同域 | [4 · 模块图](../architecture/module-graph.md) · [术语表](glossary.md) |
| ADR / concepts / deep | [ADR-0002](../adr/0002-data-stages-raw-bars-panel-not-lake-layers.md) · [数据管线](../deep/data-pipeline.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [6 · Pod book](../architecture/citadel-pod-book.md) · [5 · 风险层](../architecture/risk-layer.md)
- **源码:** 表内模块路径均在 `src/quant/`;不确定先 `rg` 再写文档
- **外部:** 能力以代码为准;文献见各架构页「深入阅读」
