# 术语表

> 每个词都给"大白话"和"在本框架里指什么"。按拼音/字母混排,Ctrl+F 搜。

## 交易/金融基础

**策略 (Strategy)** —— 一条机械的买卖规则。本框架里你把它写成一个信号函数。

**信号 (Signal)** —— 策略用来决策的数字,常表达为**权重**(每天每只标的投多少比例的钱)。

**回测 (Backtest)** —— 拿规则在历史数据上重放,看盈亏。量化的核心,也是最容易自欺的地方。

**权益曲线 (Equity Curve)** —— 你的钱随时间变化的曲线。

**Sharpe 比率** —— 每承担一份风险赚多少 = 平均收益 ÷ 收益波动(年度化)。≈1 不错,≥2 要警惕"好得不真实"。

**最大回撤 (Max Drawdown)** —— 从历史最高点跌到之后最低点,最多亏百分之几。回撤太大现实中拿不住。

**大盘 (Benchmark)** —— 市场平均表现,如 S&P 500(可买 `SPY` ETF 一键拥有)。"跑赢大盘"= 风险调整后比"买入持有"更好,极难。

**多空 / Long-Short** —— 同时做多(买涨)看好的、做空(借来卖,赌跌)看坏的。本框架的横截面多空在 research harness(`run_experiment` 的权重信号,正多负空)里表达;能否做空由 `core.market_structure.MarketStructure`(按市场 yaml 的 `trading:` 约束)裁决,`trade_mode` 闸门会拦下在不可做空的市场里硬塞单股做空的信号。

**横截面 (Cross-sectional)** —— 在同一时刻**给一堆标的排序**做决策(谁强买谁),区别于"时间序列"(看单个标的自己的历史)。

**K 线 / Bar / OHLCV** —— 一个时间段的价格,含开盘 open / 最高 high / 最低 low / 收盘 close / 成交量 volume。

**复权 (Adjusted)** —— 把拆股、分红的影响抹平后的价格。不复权的原始价在拆股那天会突然 ×N 或 ÷N,制造假的"巨幅波动"。

## 跨资产因子 / 多策略配置

> 详解见 [危机凸性 vs 做空溢价](../concepts/crisis-convexity-vs-short-premium.md)、[策略风格的光谱](../deep/strategy-styles.md)、[慢定方向+快做日内](../deep/slow-fast-layering.md)。

**四大宏观因子** —— 因子投资的基石(Asness "Value and Momentum Everywhere" 2013):**Value(价值)** 买便宜卖贵、赌均值回归;**Momentum/Trend(动量/趋势)** 买涨卖跌、赌趋势延续;**Carry** 买高 carry 卖低 carry、赚"什么都不变时的持有收益";**Quality(质量)** 买高 ROE、低杠杆、盈利稳。妙处:四个在股/债/汇/商品里都成立且彼此低相关。

**TSMOM(时间序列动量,Time-Series Momentum)** —— 每个资产只跟自己历史比:过去 N 个月(经典 12 月)累计收益为正就做多、为负做空,资产间不互比(**绝对**信号)。区别于**横截面动量**(一篮子里比相对强弱、买赢家卖输家)。源头 Moskowitz-Ooi-Pedersen 2012。

**CTA(Commodity Trading Advisor,商品交易顾问)** —— 历史遗留名,今义≈"做期货/衍生品的系统化趋势跟踪基金"(AHL/Winton/AQR managed futures)。底层引擎就是多资产、多周期 TSMOM + vol-targeting + 风险平价。卖点是**危机 alpha**(趋势顺势做空、危机里正收益)。

**Carry(套息 / 持有收益 / 展期收益)** —— 价格完全不动时,单纯因为持有头寸自然产生的收益("what you earn if nothing changes")。**FX carry**=借低息币买高息币吃利差;**债券 carry**=票息 + roll-down;**商品 carry**=展期收益(roll yield)。

**Roll-down(骑乘收益)** —— 收益率曲线向上倾斜时,债券随时间"剩余期限变短",沿曲线滑到更低收益率(更高价格)的点,即便整条曲线没动也赚价差。债券 carry 的重要组成。

**Contango / Backwardation(期货升水 / 贴水)** —— contango:远月 > 近月,做多并换月"买贵卖便宜"→ roll yield 为负,故**做空 contango**。backwardation:近月 > 远月,换月"买便宜卖贵"→ roll yield 为正,故**做多 backwardation**。商品 carry 的来源,和现货涨跌相对独立 → 和股/债低相关。

**Term premium(期限溢价)** —— 持有长久期债券、相对滚动持有短债,投资者要求的额外补偿(锁钱久、利率/通胀不确定、久期风险)。= 长端收益率里扣掉"对未来短期利率路径的预期"剩下那块。曲线陡时较厚,做多长久期吃它 + roll-down。

**久期(Duration)/ 久期风险** —— 债券价格对利率的敏感度系数:利率变 1%,价格≈变 `久期×1%`(反向)。久期 17 年的 TLT,利率 +1% → 价格≈ -17%(2022 TLT 跌 30%+ 就是久期风险活教材)。久期 = 所有现金流的加权平均回收时间(票息越低、到期越远越长)。

**凸性(Convexity,债券)** —— 久期是一阶线性近似,真实价格-利率是曲线;二阶修正项 = 凸性。利率大跌时价格涨得比久期预测**更多**、大涨时跌得**更少** → 正凸性对持有者**有利**,波动越大越明显。`ΔP ≈ -久期×Δr + ½×凸性×(Δr)²`。

**PPP(Purchasing Power Parity,购买力平价)** —— FX value 的锚:长期看同一篮子商品在两国应卖同价(汇率换算后),据此判断货币高估/低估。通俗版 = Big Mac 指数。回归很慢(半衰期 3~5 年)。实务常用**实际有效汇率**偏离而非名义 PPP,以控制和 carry 的相关性。

**EM / DM(新兴市场 / 发达市场)** —— EM=中印巴西南非韩墨等(MSCI/FTSE 按市场准入/流动性/监管分类);DM=美欧日。EM 增长高但波动大、risk-off 时被最先抛售。实测:FX value 在 G10(DM)确认、在 EM 不确认(EM 是 carry/风险资产,value 被淹没)。

**做空溢价(Short Premium / 卖风险溢价)** —— 收益本质是向市场卖保险:平时稳定收租、崩盘一次吐回(**负偏**)。carry/credit/short vol 是典型。平静期低相关是**状态依赖的幻觉**,危机里隐含空头同时引爆、相关性冲到 1。→ 只配当严格限权的卫星仓。

**危机凸性(Crisis Convexity)** —— 收益**正偏**:平时小亏小赚、危机里凸性爆发(趋势顺势做空、value 抄更深的便宜)。TSMOM / value 是典型,等价于做多期权。→ 配当核心仓(lead)。

**慢策略 / 快策略** —— 慢:低频、长持有、低换手(value/TSMOM,Sharpe 天花板低,0.4~0.8/sleeve)。快:高频、日内进出。`Sharpe ≈ 胜率优势 × √(每年独立下注次数)`,所以慢策略冒出 Sharpe 2-3 ≈ 一定是 lookahead bug。分层用法见 [慢定方向+快做日内](../deep/slow-fast-layering.md)。

**pod(策略小组)** —— 多策略平台(Citadel/Millennium)的基本单元:一个基金经理 + 几个分析师,独立跑一个策略。平台养几十上百个 pod,总部给资金 + 风控,pod 出 alpha。本仓库把一个 pod 抽象成一条**收益流**。详见 [多策略平台(pod 机制)](../concepts/citadel-multi-pod-platform.md)。

**pod book(书)** —— 把很多 pod 的收益流拼成的一本组合。本仓库 `quant.portfolio.allocation.allocate` 做这件事:每 pod 回撤止损 + 按夏普分配资金 + 去相关 + 每 pod/全书封顶。工程细节见 [Pod book](../architecture/citadel-pod-book.md)。

**Breadth(广度)/ 主动管理基本定律** —— 全式 `IR = TC × IC × √Breadth`:信息比率 = 实现效率(转移系数 TC)× 技能(预测相关性 IC)× √(每年独立下注数)。把 N 个**等质量、互不相关**的策略拼起来,组合夏普 ≈ 单个 × √N;而 **TC<1** 量化了约束(只能做多、换手上限、单仓封顶)吃掉的那部分 alpha —— TC 是"实际持仓 vs 理想无约束持仓"在风险度量下的相关性。这是"为什么要拼很多互不相关的 pod"的数学依据(Grinold-Kahn)。仓库实现:`quant.alpha.breadth`(`information_coefficient` / `transfer_coefficient` / `fundamental_law`),实测口径的 tracking-error IR 则在 `backtest.benchmark.information_ratio`。**实测发现**(`tests/integration/test_alpha_to_book_integration.py`):对一个市场中性的 Kelly 理想组合,**只做多约束能把 TC 压到负值**——它砍掉所有空头腿后,留下的多头书在风险度量下与理想**反相关**;温和的"保号限仓"(position limit)则只把 TC 从 1 略降(`0<TC<1`)。TC 因此能定量区分约束的"软硬"(Clarke-de Silva-Thorley)。

**去相关(De-correlation)** —— 刻意让 pod 之间不相关,因为只有不相关才吃到 √N 红利。本仓库 `correlation_penalty` + `allocate(decorrelate=True)`:和大盘书雷同的 pod 被降权。实测:加一个**不相关**但单看最弱的 sleeve 反而把书从 REJECT 救成 PASS(`research/citadel_book_e2e.py`)。

**回撤止损 / relock(drawdown stop-out)** —— 中央风控的自动割肉:pod 回撤过线就砍资金(本仓库 ~5%),再深就关停(~7.5%,对齐 Millennium)。`PodRiskLimits(relock=N)` 让关停 N 个 bar 后重开槽位、由新 pod 顶替(pod 替换生命周期),避免长样本把书跑空。

**中央风控(两层)** —— Citadel 的 PCG 直接向 CEO 汇报、独立于交易台,同时跑**每 pod** 和**全公司** 两层限额(回撤止损 + 总杠杆/净敞口/因子暴露)。本仓库 `pod_stopout`(每 pod)+ `cap_gross`/`cap_weights`(全书/每 pod 封顶)+ `beta_hedge`(中和因子)。

## 严谨性/统计

**幸存者偏差 (Survivorship Bias)** —— 用"今天还存在的标的"名单跑历史,漏掉了破产退市的,等于偷用未来信息。本框架用 PIT 成分股(见下方)防它。

**前瞻偏差 (Lookahead Bias)** —— 决策时用到了当时还不知道的未来信息。回测神准、实盘崩。本框架用**截断不变性闸门**机械地抓它。

**多重检验 (Multiple Testing)** —— 试得越多,运气撞到"好看结果"的概率越大。扫 50 组参数报最优 = 自欺。

**Deflated Sharpe (DSR)** —— Bailey-López de Prado 提出。根据"你试了 N 次"把观测 Sharpe 打折,告诉你"这个最优值有多真"。本框架的统计闸门。

**Purged / Embargoed Walk-Forward** —— 训练/测试切分时,剔除标签跨界的样本(purge)、并在测试段前留禁运间隔(embargo),防止特征窗口跨过边界偷看。

**Point-in-Time (PIT) 成分股** —— "某历史日期那天**实际**在指数里的名单",含后来退市的票。是幸存者偏差的解药。

**ledger(实验台账)** —— append-only 的实验记录,一次运行一个不可变 parquet 文件,可查询,作跨轮记忆。主账住在 git 仓**之外**(`$QUANT_LEDGER`,默认 `~/.quant/ledger`,ADR-0009),同机所有 worktree 共享;git 里只留派生快照 `research/ledger_snapshot.parquet` 供 web/docs 只读。

## 框架/代码

**`Symbol`** —— 标的身份证,`market.kind.code`,如 `us.stock.AAPL`、`crypto.spot.BTC/USDT`。

**`DataSource` / `Factor` / `Strategy` / `BaseBroker`** —— 四个可扩展抽象基类(ABC),换实现不影响上层。见[架构](../concepts/architecture-and-data-flow.md)。

**`load_bars`** —— 取数的统一入口,**缓存优先**:先读本地、只补缺口,重复回测零网络。

**`run_experiment`** —— 强制关卡 / chokepoint。每个回测都穿过它,自动跑一组闸门(数据质量 / 截断不变 / trade_mode / Deflated Sharpe / 评分覆盖 …,见[验证方法论](validation-methodology.md))并出判决。框架的心脏。

**artifact(数据制品)** —— 清洗过、带内容哈希版本号的数据快照。清洗在构建期做一次,所有实验只读同一版本 → 可复现。

**闸门 (Gate)** —— 一个返回 OK/WARN/FAIL 的检查。blocking 闸门 FAIL → 整个实验 REJECT。

**verdict(判决)** —— `run_experiment` 的结论:`PASS`(过了全部 blocking 闸门)或 `REJECT`。PASS 只是过了 research 闸的候选;**confirmed** = research 闸 **且** execution 闸(NautilusEngine / `book_e2e`)都过(`promote`)。

**family(家族标签)** —— 给策略归类(pairs / tsmom / 52wh…),是多重检验记账的单元:同一方向的所有尝试共享一个 family 名,累计 `n_trials` / DSR 按它累加,也用于查重和拥挤检测。**一个方向只准一个名**(别名会漏记累计 N)。

**DuckDBStore / CsvBarStore** —— 两种日线数据存储后端,都实现 `BarStore` 接口。CsvBarStore 对 git 友好(文本、可提交,CI 基线唯一后端);DuckDB 是本地查询库。日内 parquet 落盘归 `IntradayStore`(旧 `ParquetStore` 已于 qs-6yyk.1 删除)。

---

没找到的词?在 GitHub repo 里搜,或读对应概念页:[交易 101](../concepts/trading-101.md) / [架构](../concepts/architecture-and-data-flow.md) / [回测陷阱](../concepts/why-backtests-lie.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** [CONTEXT.md](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/CONTEXT.md) 术语权威
