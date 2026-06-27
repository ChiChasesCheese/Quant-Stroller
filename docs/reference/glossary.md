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

**多空 / Long-Short** —— 同时做多(买涨)看好的、做空(借来卖,赌跌)看坏的。本框架的 `PortfolioEngine` 只支持多头;多空在 research harness 里算。

**横截面 (Cross-sectional)** —— 在同一时刻**给一堆标的排序**做决策(谁强买谁),区别于"时间序列"(看单个标的自己的历史)。

**K 线 / Bar / OHLCV** —— 一个时间段的价格,含开盘 open / 最高 high / 最低 low / 收盘 close / 成交量 volume。

**复权 (Adjusted)** —— 把拆股、分红的影响抹平后的价格。不复权的原始价在拆股那天会突然 ×N 或 ÷N,制造假的"巨幅波动"。

## 严谨性/统计

**幸存者偏差 (Survivorship Bias)** —— 用"今天还存在的标的"名单跑历史,漏掉了破产退市的,等于偷用未来信息。本框架用 PIT 成分股(见下方)防它。

**前瞻偏差 (Lookahead Bias)** —— 决策时用到了当时还不知道的未来信息。回测神准、实盘崩。本框架用**截断不变性闸门**机械地抓它。

**多重检验 (Multiple Testing)** —— 试得越多,运气撞到"好看结果"的概率越大。扫 50 组参数报最优 = 自欺。

**Deflated Sharpe (DSR)** —— Bailey-López de Prado 提出。根据"你试了 N 次"把观测 Sharpe 打折,告诉你"这个最优值有多真"。本框架的统计闸门。

**Purged / Embargoed Walk-Forward** —— 训练/测试切分时,剔除标签跨界的样本(purge)、并在测试段前留禁运间隔(embargo),防止特征窗口跨过边界偷看。

**Point-in-Time (PIT) 成分股** —— "某历史日期那天**实际**在指数里的名单",含后来退市的票。是幸存者偏差的解药。

**ledger(实验台账)** —— append-only 的实验记录,一次运行一个 parquet 文件,可查询、可提交进 git,作跨轮记忆。

## 框架/代码

**`Symbol`** —— 标的身份证,`market.kind.code`,如 `us.stock.AAPL`、`crypto.spot.BTC/USDT`。

**`DataSource` / `Factor` / `Strategy` / `BaseBroker`** —— 四个可扩展抽象基类(ABC),换实现不影响上层。见[架构](../concepts/architecture-and-data-flow.md)。

**`load_bars`** —— 取数的统一入口,**缓存优先**:先读本地、只补缺口,重复回测零网络。

**`run_experiment`** —— 强制关卡 / chokepoint。每个回测都穿过它,自动跑四道闸门并出判决。框架的心脏。

**artifact(数据制品)** —— 清洗过、带内容哈希版本号的数据快照。清洗在构建期做一次,所有实验只读同一版本 → 可复现。

**闸门 (Gate)** —— 一个返回 OK/WARN/FAIL 的检查。blocking 闸门 FAIL → 整个实验 REJECT。

**verdict(判决)** —— `run_experiment` 的结论:`PASS`(过了全部 blocking 闸门)或 `REJECT`。

**family(家族标签)** —— 给策略归类(pairs / tsmom / 52wh…),用于查重和拥挤检测。

**DuckDBStore / CsvBarStore / ParquetStore** —— 三种数据存储后端,都实现 `BarStore` 接口。CsvBarStore 对 git 友好(文本、可提交);DuckDB 是本地查询库;Parquet 是二进制归档。

---

没找到的词?在 GitHub repo 里搜,或读对应概念页:[交易 101](../concepts/trading-101.md) / [架构](../concepts/architecture-and-data-flow.md) / [回测陷阱](../concepts/why-backtests-lie.md)。
