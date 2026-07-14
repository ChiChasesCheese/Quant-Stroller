# 历史战役归档(2026-07-07 模块化重组前的时间顺序日志)

> **⚠ 开放票已迁 beads(2026-07-13)**:接活用 `bd ready --json`,本文件此后只存叙事
> 档案/历史判决,**禁增 `- [ ]` 任务票**(纪律见 CLAUDE.md「Backlog 票据系统」)。

> 索引:[research/backlog/README.md](README.md)。**这是只读历史存档**,2026-07-07 之前这个仓库的
> BACKLOG 按时间顺序记流水账,重组后改按模块组织(见同目录其他文件)。已被模块化版本覆盖的内容
> 在这里只留一行指针,避免同一份历史两处维护、内容漂移。

## 数据可达性表(2026-07-09 从主 BACKLOG 顶部移入 —— 已过期,不再是当前约束)

> **过期原因**:下表描述"执行沙箱只放行 raw.githubusercontent.com"时代的可达数据镜像
> 清单(2026-06-23 实测)。[`backlog/data.md`](data.md)「扩 sandbox allowlist」条目记录
> 2026-06-26 维护轮已**网络全放行**,`routine.md`「数据获取」一节同步为最新版本("网络
> 已全放行——不再有'沙箱只放行单域名'的限制,正常出站即可")。保留下表**仅作历史参考**
> (曾经的约束长什么样),不代表当前数据可达性——当前状态见各数据源模块的实测记录。

| 资产 | raw.githubusercontent.com 路径 | 字段 | 覆盖 | 备注 |
|---|---|---|---|---|
| 美股指数 | `vijinho/sp500/master/csv/sp500.csv` | OHLC + Adj Close + Volume | 1950→2018 | 真·日线 OHLC，但止于 2018（无 COVID/2022） |
| VIX | `datasets/finance-vix/master/data/vix-daily.csv` | OHLC | 1990→今 | VRP 的隐含波动腿 |
| FX（仅收盘） | `datasets/exchange-rates/main/data/daily.csv` | 收盘 vs USD | 1971→2026 | ~9 个自由浮动主流币种；close-only，交叉汇率合成 |
| crypto | `coinmetrics/data/.../csv` | close | 2018→今 | 仅交叉验证 |

## 当前最强 lead:G10 FX value(2026-06)

迄今**最接近真 edge** 的信号(用新 fx.spot 市场):G10 发达 FX 对长期均值(3yr)的回归,做多便宜、做空贵,dollar-neutral。
- **OOS Sharpe 0.60**、Sortino 1.41、MaxDD 仅 -17%、胜率 62.6%、PF 1.77、COVID +2.34、因果过闸门。
- **全历史(2003-2025)下穿过全部四道闸门**(n_trials=2 诚实计数 P=0.98 → PASS;n_trials=3 保守 P=0.94 → REJECT)—— **项目第一个 gate-clearing lead**,但**在显著性边界上**(再多试一个 FX 因子就翻回)。Sharpe 0.61、MaxDD -17%、胜率 64%、PF 1.74、COVID +2.34。脚本 `research/fx_value_full_e2e.py`。**⚠️ 边界结果,部署前必须做真正的 forward OOS 确认,不是再挖。**
- **EM FX 不确认**(Sharpe 0.24、COVID -1.59):EM 是 carry/风险资产,value 被淹没 → 这是**发达 FX 特有**的均值回归。
- 脚本:`research/fx_value_e2e.py`(G10)/ `research/fx_value_em_e2e.py`(EM 对照)。
- **下一步(真价值方向)**:① FX carry(另一个发达 FX 因子,需利率/远期代理);② 更干净的 value anchor(实际有效汇率/PPP);③ 发达 FX 上 value+carry+momentum 组合(用 model.ic_weight)。这是项目"找到能赚钱策略"目标目前最有希望的一枪。


- **FX carry / value+carry(P0 已做,2026-06)**:用 FRED 真利率(IR3TIB01,免费)做了 carry。裁决:**carry 单独弱(Sharpe 0.28)且危机崩**(COVID -0.01、2022 -0.22,经典"压路机前捡钢镚"),REJECT;**value+carry 等权组合反而稀释(0.31 < value 0.61)** —— 强弱信号等权拼被拖向均值,且 value 加权=拟合。**FX 结论:value 单独(0.61 borderline PASS)就是答案,carry/组合不加分。** 数据瓶颈(利率表)已解决:`research/fx_carry_e2e.py` 的 FRED 拉取可复用。


- **Directional Change (DC) / intrinsic-time(2026-06,fan-out 3 市场)**:验证 Olsen 的 DC 方法论(事件采样 + overshoot≈θ scaling law + multi-threshold)。core 已模块化(`alpha/directional_change.py`,因果信号过截断闸门)。三市场全 **REJECT**:FX multi-Sharpe **-1.21**(日频把 tick 级规律抹平,edge 反转)、美股 **-0.70**(scaling law 崩、whipsaw+成本打死)、crypto **0.31**(最不差,crypto 够 trendy 但 -66% 回撤、DSR P=0.37 与运气无异)。scaling law 形状到处都在、量级只在 FX tick 级才 ~1.0(crypto 1.7-2.6×θ)。multi 处处 ≤ best single(跨尺度分散没兑现)。**结论:Olsen 的 overshoot edge 是 tick/HFT 级事实,日频 + 成本墙下死透 —— 再次印证项目"微结构 alpha 死在分辨率+成本"的长期发现。** e2e:`research/dc_{fx,equity,crypto}_e2e.py`。

## 框架基建升级（2026-06,自主迭代轮)(历史存档 —— 该能力现已是仓库基本盘,详见 CLAUDE.md 正式说明)

研究工具大幅扩容 —— 选题/做研究前先看 [`docs/reference/capabilities.md`](../../docs/reference/capabilities.md)。新增可直接用的:

- **`run_experiment` 增强**:`construct=` 钩子(组合构造/风控:`portfolio.construction` 的 vol_target/turnover_blend/risk_parity/MV、`portfolio.sizing` 的 cap_position/max_positions)、`engine=` 可换回测引擎、结果 `detail` 含 `metrics`/`trades`/`oos_returns`。构造器与信号复合后**截断闸门自动验因果**。
- **特征/模型**:`alpha.features`(cs_zscore/neutralize/winsorize/lag,别再手搓);`model.combine`(ic_weight/rolling_ridge,OOS 因果组合)。
- **纪律搜索**:`experiment.search.sweep` —— `n_trials = 网格大小`机械计入多重检验,`best()` 只返真 PASS。
- **评估**:`backtest.report.format_report`(freqtrade 级,含 regime+benchmark)、`backtest.regime`、`backtest.benchmark`、`backtest.costs.realistic_cost_bps`、`backtest.trades`(交易质量指标)。
- **范本**:`research/*_e2e.py` 每个能力都有 committed-数据 e2e;`research/capstone_e2e.py` 串全栈。
- **硬化**:全仓库 `mypy --strict` 0 + `ruff` 0;299 tests。保持绿。

_2026-06 更新。_

## 宏观数据层（2026-06-28 落地，新品类）(历史存档 —— 该能力现已是仓库基本盘,详见 CLAUDE.md 正式说明)

第一个**宏观数据层** + 指标 + 仓位叠加层 —— 给"指导仓位/牛熊管理"铺好地基。

- **数据**:`quant.data.macro` —— 源无关(`MacroSource`),EODHD 现用 + Yahoo 免费兜底(`CompositeMacroSource`),git-friendly CSV `MacroStore`,cache-first `load_macro`/`macro_panel`。committed 基线 `market_data/macro/` 2004→今:收益率曲线(UST3M/2Y/5Y/10Y/30Y)、VIX、DXY、HYG/LQD、跨市场参照 SPX/EEM/EURUSD/BTC。CLI `quant macro` / `quant macro-ingest`。seed:`scripts/seed_macro_data.py`。
- **指标**:`quant.macro.indicators` —— term_spread、realized_var、VRP、credit_spread_proxy(代理,真 OAS 需未来 macro API)、`macro_risk_off_score`/`macro_risk_state`。全部 shift(1) 因果。可作 model feature 复用。
- **叠加层**:`quant.macro.overlay.MacroRegimeOverlay` —— risk-off 降险,ConstructFn 兼容(进 run_experiment),可链 vol_target。
- **EODHD 权限边界(2026-06-28 实测,付费月订阅,10万/日)**:✅EOD `*.GBOND`/`VIX.INDX`/`DXY.INDX`/`*.US`/`*.FOREX`/`*.CC` + sentiments;❌`macro-indicator`(GDP/失业率)、`economic-events`(日历)被 403 —— 已用 `EODHDIndicatorSource` 桩铺路,开通后删一行 skip 即用。
- **核心发现(`research/macro_indicators.md`)**:宏观状态是**跨市场一致的*波动率*定律**(risk-off → 更高前向波动,SPX/EEM/EURUSD/BTC 4/4 同号),**不是股票收益择时信号**(1/4)。→ **用于仓位 sizing,不用于牛熊收益择时**。VRP>0 是少数能用的降险 overlay(清 C2)。朴素 "risk-off 清仓" gate 在 V 型危机会误时(再证 #28/#45 裁决)。
- **前瞻式 vol target(已落地,`MacroVolTarget` + `research/macro_vol_target_e2e.py`)**:用宏观加权的前瞻波动预测做 vol targeting,**击败反应式 vol_target** —— SPX 上 Sharpe 0.78 vs 0.77、MaxDD −19% vs −21%、**COVID −4.7% vs −10.2%**(预判式提前降险,反应式太慢)。这解开了"连续 sizing 有效 vs 二元 gate 误时"的张力:**用宏观做连续 vol sizing,别做二元清仓。**
- **下一步**:把 `MacroVolTarget` 接进多资产组合构造器作默认风险层;开通后接 GDP/失业率/PMI 增长轴(与本轮的风险轴正交)。

_2026-06-28 更新。_

## 日内(1min)能力(2026-06-28 落地,3 阶段)(历史存档 —— 该能力现已是仓库基本盘,详见 CLAUDE.md 正式说明)

框架现在**能处理日内**了(数据→存储→回测→滑点),不再结构性无能。3 阶段全落地(spec 在 `docs/superpowers/specs/2026-06-28-intraday-*`):

- **P1 数据层**:`EODHDIntradaySource`(1m/5m/1h,`/api/intraday`,分块)+ `IntradayStore`(分区 parquet,`data/intraday/` **gitignored**,完整 BarStore→cache-first;R2-ready)+ `core/clock` 的 `bars_per_year`/`session_mask`。CLI `quant ingest -t 1m` 经 `is_intraday` 路由。**EODHD 日内深度:1m≈120天、5m≈600天、1h≈数年**(免费 Yahoo 1m 仅 7 天)。
- **P2 回测+滑点**:`IntradaySessionEngine`(镜像 VectorEngine,但 `session_returns` 把跨 >1.5× 模态间隔的收益置零→不吃隔夜跳空;市场无关)+ `backtest.slippage.intraday_cost_bps`(bar 级 价差+冲击+下限,进 `run_experiment(fee_bps=)`)+ `BTEngine(slippage_perc=)` 事件驱动校验。`engine.py` 改惰性导入修了潜在循环。
- **P3 第一个日内 alpha**:**日内动量(Gao-Han-Li-Zhou)REJECT**——SPY 5m 净 Sharpe −0.85(0.5× 成本仍 −0.46,样本里偏反转)、DSR FAIL、跨市场全负(AAPL/MSFT/BTC)。能力端到端跑通,信号诚实失败,印证"日内 alpha 难"。`research/intraday_momentum_e2e.py` / note `research/intraday_momentum.md`。

**日内的两道墙(给后续)**:① 数据深度——1m≈120天/5m≈10个月,样本饥饿,需前向累积(`load_bars` cache-first 已支持,routine 每轮累积)或 R2;② 成本墙——per-minute 信号必死(smoke −188 Sharpe),只有低换手(≤1 trade/day)有戏,且防偷看要比日线严三倍(fill/点差/延迟)。**别再做 per-minute 微结构变体**,除非有 tick 级数据 + 真实撮合。

- [x] **前向累积 routine(2026-06-29,DONE)**:`quant.data.intraday_accumulate.accumulate(symbols, timeframes)` + CLI `quant intraday-accumulate -s crypto.spot.BTC/USDT -t 5m`。薄封装 cache-first `load_bars` 入 `IntradayStore`,每次跑把最新 bar 追加、coverage 向前棘轮。已实测:本地已累积 **82,727 根 5m BTC(2025-09→今)**。**低换手候选(≤1 trade/day)现已解锁**——但 10 个月深度仍不够过 DSR(墙①未消),真·候选研究等深度继续累积/上 R2 后再做,别用 10mo 出"确认"结论。

_2026-06-28 更新。_

## A股数据层 + 远程 fornax 架构(2026-06-29 落地,重大新品类)(历史存档 —— 该能力现已是仓库基本盘,详见 CLAUDE.md 正式说明)

**本地 Claude × 远程算力** 架构落地:借用服务器 **fornax**(SSH `chi-chenheng`,104核/377G/8×3090)。框架装进远程 conda `zc` 环境,凭证(`.env` + gh/git)= 本地。执行循环:本地编辑 → `git push fornax main` → `scripts/fornax '<cmd>'` 远程跑。完整协议见全局 `~/.claude/CLAUDE.md` 与 routine.md「执行环境」节。**注意远程用 `conda run -n zc`,不是 uv;只用后 4 卡 GPU。**

**A股数据(`~/dataset/cn_stock`,jqdata,只读)解锁了之前全部 data-gated 的横截面/基本面题**:5511 股日线 OHLC(2005→2026)、财务三表、**PIT 指数成分**(HS300/ZZ500/ZZ1000/SZ50)、行业。A股同时具备横截面广度 + 基本面 + 去幸存者 universe → **C7 BAB、C8 横截面52周高点、残差动量、PEAD、Quality/Value 现可在 A股 PIT universe 上做(升 P0)**,不再 data-gated。

**架构 smoke(`research/cn_ashare_smoke_e2e.py`)**:远程跑通框架 gated harness(HS300 PIT 939 名 ever-member,2005→2026)。两个快测因子**都 REJECT**(仅验管线):
- `cn_xs_reversal`(5日横截面反转):full Sharpe **−2.58**、−99% 回撤 —— 高换手 × 成本墙打死(再证项目"高换手微结构 alpha 死于成本")。
- `cn_xs_momentum`(12-1):full Sharpe **0.20**(弱)、COVID +1.23 / 2022 −0.62、DSR FAIL。
- **教训**:A股横截面**别做朴素高换手反转**;朴素动量弱。真机会在**基本面题**(PEAD/Quality/Value)和**低换手 BAB/残差动量**,且必须扣 A股真实成本(印花税 5bps 卖方 + 佣金 + 涨跌停不可成交 + T+1)。

**caveat / 基建 TODO(A股)**:① cn_stock 价格 `factor` 全为 1.0 → 未做分红复权(或已前复权),长持因子需向 chenheng 确认下载口径;② smoke 只过滤了停牌(`paused`),完整版要建模涨跌停(`high_limit/low_limit`)+ T+1 + 卖方印花税;③ 完整接入仍 TODO:[ ] `cn.stock` DataSource + market yaml + Symbol 解析;[ ] A股 PIT universe helper(仿 `SP500Universe`);[ ] A股成本模型;[ ] 财务三表→基本面因子 loader。

**5 因子 e2e 扫描(`research/cn_factors_e2e.py`,2026-06-29,HS300∪ZZ500 PIT,月度调仓,基本面按 pubDate 无前视)**:

| 因子 | Sharpe@10bps | MaxDD | @20bps | 机制 |
|---|---|---|---|---|
| **PEAD(净利同比) ★lead** | **0.74** | -29% | **0.60** | 盈余漂移,零售反应不足。**扛 2× 成本**、72d 持仓、20y +132%。**最强 A股 lead** |
| 质量·ROE | 0.19 | -48% | 0.08 | 弱 |
| 换手率(低换手) | 0.10 | -62% | 0.03 | 弱,DD 巨大 |
| 低波动(20d) | -0.20 | -60% | -0.32 | **L/S 形式在大盘股上竟为负**(文献是 long-only tilt 强;短高波腿在牛市被打) |
| 月度反转 | -0.31 | -63% | -0.52 | 即便降到月度仍弱(日频版 smoke -2.58 死于成本) |

- **裁决**:5 个全 REJECT 严格验收(无一 Sharpe≥1.0)。但 **PEAD 是真 lead**:0.74、扛 2× 成本、低 DD,DSR P=0.88(差 0.07,且是"试5个"的诚实 haircut——PEAD 是强先验异象,confirmatory 而非 data-mined,焦点化后大概率过)。**下一步聚焦 PEAD**:① 用标准 SUE(标准化超预期)替代裸 YoY;② event-time 持仓(pubDate 起 60d);③ long-only 可部署版(A股难融券做空);④ forward OOS。这是 5 个里唯一值得做成 PR 的。
- **教训**:A股低换手基本面(PEAD/质量)> 量价因子(反转/换手/低波 L/S 在此 universe 全负或弱)。量价 L/S 的巨大 DD(-60%)源于 A股风格剧烈轮动(2015 小盘泡沫 / 2017 / 2021 切换)的因子崩溃。**A股真机会在基本面 + 事件驱动,不在量价 L/S。**

**工程化/风控消融(`cn_factors_refined_e2e.py` + `cn_pead_variants_e2e.py`,2026-06-29)** —— 回答"为啥 DD 高 / 工程化是否更好":
- **DD 高的三因**:① 裸因子是隐含**行业赌注**(行业中性化把换手率 DD 从 -62%→-39%);② **naive vol-target 加杠杆**会撬高 DD(低波组合被 lever 到 3x 够目标波动→崩,这是第一版 refined 反而更差的元凶);③ 20 年穿越 2008/2015 巨震,单因子 L/S 本就吃 -30%+。
- **工程化是因子相关的,不能无脑套**(PEAD 5 变体消融):**只降杠杆**(vol-target 仅缩不撬)PEAD 0.74→**0.79**、DD -29%→**-26%**(双改善 ✓);winsor 无效(盈余同比不靠异常值);**行业中性对 PEAD 倒退**(0.74→0.52,剥真信号);**纯多头崩**(0.11,A股长期 beta≈0 但巨震,多头被淹没→L/S 才对)。
- **refined lead = PEAD「裸 L/S + 只降杠杆」:OOS Sharpe 0.79、MaxDD -25.6%、Sortino 1.17、扛 2× 成本、20y +127%、72d 持仓。** DSR P=0.90(5-trial haircut;PEAD 是 confirmatory 强先验异象,若作 pre-registered 单假设 n_trials=1 大概率过)。**这是 repo 目前最强的 A股 lead,值得做成 PR**:下一步用标准 SUE(标准化超预期)替裸 YoY + event-time 持仓 + forward OOS。
- **成本敏感性平滑扛得住**(真 edge 标志):0bps Sharpe 0.94 / 10bps 0.79 / 20bps 0.63,CAGR 10.2%/8.4%/6.5%(对比日频反转 smoke 成本翻倍 -83%→-99% 的脆)。
- **vs Buy&Hold(等权全市场)+ 时间稳健性**:全样本(21y)B&H Sharpe 0.36 / MaxDD **-75%**(靠 2007/2015 泡沫拉总收益 +256%,但腰斩再腰斩没人扛);**近10年(2016→)B&H = -2.8%(失去的十年)、Sharpe 0.08**,而 **PEAD-D 近10年 +41% / Sharpe 0.69 / MaxDD -25.6%**。→ ① 市场中性 alpha **不靠市场涨**(A股十年不涨它照赚 7.4%/年);② **edge 在最近10年依然在**(0.79→0.69),不是远古数据残留 —— 多数因子近年失效,它没有。**部署形态**:long PEAD 篮子 + short 股指期货(IF/IC)对冲 beta(单票融券难,纯多头版被 beta 淹没 Sharpe 仅 0.11)。

- **⛔ 改判 REJECT(2026-06-29,可部署形态)** —— `cn_pead_strategy_e2e.py` 在**真实管线**(CNStockSource + `MarketStructure(cn.stock)`:单票禁空/涨跌停/T+1)+ SUE 信号 + 多篮子−股指期货对冲上重跑:**塌到 Sharpe 0.08(full)、forward OOS(2023-06→)= −0.92、DSR P=0.40**。**根因:之前 0.74-0.79 的 alpha 几乎全在"做空底部分位单股"那条腿,而 A股单票不能做空**;可交易的多腿对市场超额仅 0.08。**这正是 MarketStructure 层的价值——抓出"学术溢价=做空假象、落地即死"。别再把 0.79 当结果引用。** 详见 `research/rejected/cn_pead.md`。重启条件:有真实融券 borrow universe(可空底部 SUE 票)或更强的纯多头增强。
- **A股总教训(更新)**:量价 L/S 全负、PEAD 落地死于禁空 → **A股对"需要做空的横截面因子"系统性不友好**。下一枪应找**纯多头就有超额**的机制(指数增强 tilt)或**真能空的标的**(股指期货择时/期限结构,不依赖单票空头)。

**⚠️ A股数据处理铁律(2026-06-29,`cn_lowvol_e2e.py` 踩出来,以后所有 A股研究必守)**:
- **收益必须用 `close/pre_close - 1`,不是 `close.pct_change()`**。jqdata 价格 `factor` 全 1.0(**未复权**),有 841 起/335k 日的分红送转(**单日最大除权跳空 75%**),朴素收益把除息当暴跌、**剧毒于波动率因子**。实测同一低波策略:朴素 Sharpe **0.09** → 正确复权 **0.32**(3.5×)。`pre_close` 是分红送转调整后的前收,`close/pre_close` 才是真实总收益;回测把 `adj = cumprod(close/pre_close)` 当 close 传进去即可。
- **修了 `cn_stock.yaml` 印花税 `stamp_tax_bps: 50→5`**(注释写 0.05%=5bps,50 是 10× 错、2008 前老税率)。
- **低波 long-only(正确数据)= REJECT**:Sharpe 0.32 / CAGR 4% / MaxDD -32%,**跑不赢等权 B&H 的 0.56**(B&H CAGR 12.6% 但 MaxDD -72%)。低波只是"回撤减半"的防御版,不是风险调整的超额。详见 `research/cn_lowvol.md`。
- 已验证可复用管线:PIT universe + `MarketStructure(cn.stock)` + `market=`(242 年化 + trade_mode 闸)+ **月初(因果)调仓过 truncation 闸**。

## 5 市场 fan-out(2026-06-29,5 个并行 agent,新架构 + fornax 数据)

每个 agent 用新架构(`market=` 自动年化+trade_mode、`MarketStructure`、市场无关 `cross_section` 因子、`cn_panel`/`sp500_panel`/`UniversePanel`)在一个市场跑一个朴素单因子,过同一套闸门。**5/5 全 REJECT(都 DSR FAIL)**:

| 市场 | 因子 | 头条 Sharpe | vs 基准 | DSR P | 判定 |
|---|---|---|---|---|---|
| 美股 | 低波(long-only,25票基线) | 0.79 | ≈SPY 0.80,但 DD -24% vs -34% | 0.94 | REJECT(差一点) |
| crypto | 横截面动量(L/S,coinbase 9对) | 0.72 | > BTC 0.63 | 0.76 | REJECT |
| A股 | 12-1 动量(long-only) | 0.47 | < EW B&H 0.56 | 0.81 | REJECT |
| 商品 | 12月动量(L/S,12 个月频) | 0.30 | < 篮子 0.59 | 0.55 | REJECT |
| FX | G10 value(L/S,Fed H.10) | 0.08 | < B&H 0.15 | 0.45 | REJECT |

- **重要纠正:G10 FX value 旧 lead(~0.61)被证伪** —— 在更长更权威的 Fed H.10 面板(1975→,OOS 2000-2026)上重测,两种构造 gross 都 ≤0.12、net ~0.07,**那个 0.61 是旧 Yahoo 2003-2025 短窗口 + 有利的 2010s OOS 半段的 artifact,不复现**。FX value 是真·premium 但太弱,非可部署。
- **元结论(50+ 历史 PR + 本轮 5 市场共同指向)**:**任何朴素、公开数据、单因子,在任何市场都不是可部署 edge** —— 几乎都 Sharpe 0.3-0.8、过不了 DSR、且常输给买入持有。低波是唯一"真但弱"的(美股/A股都跑赢 B&H 的回撤,Sharpe 持平)。
- **下一步:停止单因子挖掘,转多因子/多资产组合**。这几个 sleeve 是**不同资产类别 → 结构低相关**,正统答案是用 `model.combine`(OOS IC 加权)+ `portfolio.construction`(risk_parity/vol_target)拼成多资产组合、测组合(alpha 在分散里)。候选:美股低波 + crypto/A股/商品动量(FX value 太弱踢掉)。若组合也过不了 → pivot 到"风险管理 beta"(低波+vol_target,卖回撤减半而非超额)。

### 多资产组合实测(`research/multi_asset_combo_e2e.py`)

risk-parity 拼 4 个跨市场 sleeve 的月度收益。**相关性矩阵证实分散假设成立**(两两 ρ **0.00-0.27**,商品跟谁都≈0):

| 组合 | 窗口 | Sharpe | MaxDD | vs 最佳单 sleeve | DSR |
|---|---|---|---|---|---|
| ex-crypto(美低波+A动量+商品动量) | 2005-2026,253月 | **0.83** | -27% | > 0.77 | P=0.74@3trials(**临界**,@1trial 过) |
| 全 4 sleeve(含 crypto) | 2021-2026,65月 | 0.62 | **-13.9%** | ≈0.61 | P=0.54 fail |

- **分散是真的、但只是温和**:组合 0.83 > 最佳单 sleeve 0.77,迄今**唯一上 0.8 的 book**;近窗口分散把回撤砍到 -13.9%。但**没到 √N 的梦**(us_lowvol risk-parity 占 0.59 主导、cn/商品偏弱、非完全不相关)。
- **仍卡 DSR(临界)**:n_trials=3 保守扣 P=0.74;当单一预注册假设(n_trials=1)则过。比单因子"齐刷刷 flat REJECT"是**质的改善**。
- **要真正过线 → 加更多不相关 sleeve**(分散收益随 N 累积):美股横截面动量(异于低波)、TSMOM/趋势(危机凸性、与横截面因子正交)、债/金 carry。N 从 3 推到 5-6 很可能过 DSR。**下一枪,不是放弃方向。**

### 顶级基金多资产 book + 趋势王牌(`research/multi_asset_book_e2e.py`)

加两个 sleeve:**美股横截面动量**(单独 Sharpe 1.03)+ **多资产 TSMOM 趋势/CTA**(单独 1.08,危机凸性,对股票因子相关仅 0.10-0.14)。5 sleeve risk-parity + 10% vol-target。**用滚动样本外权重(无前视)才诚实**:

| 构造(10% vol-target,2005-2026,253月) | Sharpe | CAGR | MaxDD | skew | DSR P@1 |
|---|---|---|---|---|---|
| 等权 | 1.02 | 12.1% | -18.7% | -0.44 | 0.81 |
| risk-parity 全样本权重 | 1.17 | 14.1% | -19.5% | -0.42 | 0.85 |
| **risk-parity 滚动 OOS 权重(诚实)** | **0.97** | 11.2% | **-15.4%** | -0.81 | 0.78 |

**危机年(滚动 OOS book vs SPY)**:2008 **-5.2%** vs -38.3% | 2015 +14% vs -0.8% | 2018 -1.3% vs -6.3% | 2020 +12.7% vs +16.2% | 2022 **-0.2%** vs -19.5%。趋势在崩盘里赚钱,book 回撤是 SPY 的 ~1/3、Sharpe ~2×。

- **从"单因子全 REJECT"到"机构级可部署 book"**:OOS Sharpe ~1.0、CAGR 11%、MaxDD -15%、危机稳健。分散假设成立(等权也 1.02,稳健于权重)。
- **DSR 仍 flag,但诊断清楚了:不是"没 edge",是负偏 skew -0.81 + 肥尾 kurt +3.2**(长多头股票腿尾部齐跌)。DSR 正确地对带左尾的 Sharpe~1.0 打折。
- **尾部管理实测(都做了)**:
  - **VRP/regime 降险 overlay(`quant.macro.overlay`)反而伤害**:skew -0.81→-1.17、DSR 0.78→0.76。原因:滞后的 regime 择时与 book 里已有的趋势 sleeve **冗余 + 误时**(砍在崩盘后、错过反弹)。**再次印证 macro 是波动率 sizing 定律、非收益择时**。
  - **超配趋势(45%)有效但不够**:trend 是正偏源,skew -0.81→-0.68、Sharpe→1.14,但 DSR 仍 0.84。
  - **5 个构造全稳定落 P=0.76-0.85,无一到 0.95** —— 负偏是多头股票腿的**结构性**属性,非单个 overlay 可消。
- **诚实终点 + 纪律**:**停手**。继续找"恰好过 0.95 的权重/overlay"= 多重检验作弊,正是 DSR 闸门要防的;且结果在 0.76-0.85 稳健,不是能诚实 tweak 过的刀刃。**book 是真·机构级结果(经济上可部署,Sharpe~1.0/危机稳健),DSR 的 0.85 是"很可能真但样本+肥尾下不到 95% 确定"的诚实置信**。真要过线需**新证据**(更长样本/日频→更多 obs 收紧 DSR、更多正偏 convexity sleeve、或前向 paper-trade 攒真 OOS track record),不是调参。

_2026-06-29 多资产组合 + 趋势 book + 尾部管理实测(诚实终点)。_

_2026-06-29 更新。_
