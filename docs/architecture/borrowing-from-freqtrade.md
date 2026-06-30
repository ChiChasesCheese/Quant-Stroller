# 借鉴 freqtrade 的回测设计

> 这页用 [seam 词汇](seams.md)(深度 / 适配器 / 删除测试 / locality)把 freqtrade 的回测和我们的回测放在一起对照,挑出**值得复刻的**和**不该照搬的**。承接 [两个世界](data-flow.md) 和 [BacktestEngine 加深提案](advanced.md),不与它们冲突。
>
> ⚠️ 第 3 节里的代码是**设计草图(提案)**,不是现有代码。第 1、2、4 节里贴的我们这边的代码是**已验证的现有代码**(签名抄自源文件)。
>
> 📎 这页只深挖**回测范式**这一个点。想看 freqtrade **全部子系统**(实盘环 / 策略回调 / 动态加载 / 交易所 / pairlist / protections / hyperopt / FreqAI / Edge / 持久化 / 钱包 / RPC)的逐一对照与功能优化建议,见 → **[freqtrade 全架构对照(逐子系统)](freqtrade-full-comparison.md)**。

---

## 0. 一句话结论

freqtrade 是 **事件驱动、逐笔交易清单(trade list)** 的回测;我们是 **横截面、向量化权重(weights × returns − turnover×cost)** 的回测。两者算的东西本质不同:**逐笔清单解锁 win rate / profit factor / expectancy / trade duration —— 这批"交易质量"指标我们现在一个都没有**,而它们恰恰是从权重矩阵里可以低成本派生出来的。这是本页最该带走的提案。反过来,freqtrade 的单标的/单策略、无横截面、无反过拟合闸门,是我们**刻意不照搬**的部分。

---

## 1. 两种回测范式

### 1.1 freqtrade:事件驱动 + 逐笔交易清单

source(`freqtrade/optimize/backtesting.py`,verified)的形状是:

- 入口 `backtest()` → `time_pair_generator(...)` 按 `(current_time, pair, row, is_last_row, trade_dir)` **逐根 K 线**推进,每根调用一次 `backtest_loop(row, pair, ...)`。
- 进场:`check_for_trade_entry(row)` 命中且 `trade_slot_available()` → `_enter_trade()` **new 一个 `LocalTrade`**,记 `open_rate / open_date / stake_amount / amount / is_short / leverage`,挂一个 entry `Order`。
- 出场:`_check_trade_exit()` → `should_exit()` 产出 `ExitCheckTuple`,`trade.close()` 写 `close_rate / close_date`,`recalc_trade_from_orders()` 结算盈亏。
- **产物是一张交易清单**:每一笔有进场价、出场价、手续费、持仓时长、盈亏、出场原因(`roi / stop_loss / trailing_stop_loss / exit_signal / custom_exit / liquidation / force_exit`)。

**关键洞察**:win rate / profit factor / expectancy / 平均持仓时长 / 出场原因分布,**全都是这张清单的派生统计** —— 有了逐笔记录,这些是 group-by;没有逐笔记录,这些根本算不出来。

```mermaid
flowchart LR
    BARS["逐根 K 线"] --> LOOP["backtest_loop<br/>逐笔开/平仓"]
    LOOP --> TL["trade list<br/>(每笔: open/close/fee/duration/profit/reason)"]
    TL --> STATS["win rate · profit factor<br/>expectancy · avg duration<br/>exit-reason breakdown"]
    TL --> EQ["equity curve → sharpe/dd"]
```

### 1.2 我们:横截面 + 向量化权重

我们的研究主路径是 `run_experiment` 里的 `_oos_returns`(`experiment/harness.py`,verified)。它不走逐笔,而是一步矩阵运算:

```python
# experiment/harness.py — 现有代码
w = signal_fn(win).shift(1)...fillna(0.0)        # 权重面板 (dates × tickers)
dw = w_test.diff().abs().fillna(0.0)             # 换手 = 权重变化
cost = dw.sum(axis=1) * fee                       # 或 (dw * fee_panel).sum(axis=1)
port = (w_test * rets.loc[test]).sum(axis=1) - cost   # 组合日收益
```

整个回测就是 `weights × returns − turnover × cost` 求和成一条组合收益序列,再 `compute_metrics` 出 sharpe/sortino/dd/calmar。**没有"一笔交易"这个对象** —— 只有每天的权重和每天的换手。

```mermaid
flowchart LR
    PANEL["权重面板 (dates × tickers)"] --> RET["× returns − Δw × cost"]
    RET --> PORT["组合日收益序列"]
    PORT --> M["compute_metrics<br/>sharpe/sortino/dd/calmar"]
    PORT -. "没有 trade list" .- X["✗ win rate / profit factor<br/>✗ expectancy / duration"]
```

### 1.3 各自能算什么 / 不能算什么

| 指标 | freqtrade(逐笔) | 我们(向量化权重) |
|---|---|---|
| equity curve / sharpe / sortino / max_dd / calmar | ✅ | ✅(`compute_metrics`) |
| **win rate(胜率)** | ✅ | ❌ 没有"一笔"概念 |
| **profit factor(盈亏比)** | ✅ | ❌ |
| **expectancy(每笔期望盈亏)** | ✅ | ❌ |
| **平均持仓时长 / 交易笔数 / 换手分布** | ✅ | ⚠️ 换手有(`dw`),但没"一笔"的时长 |
| **出场原因分布**(止损 vs 信号 vs ROI) | ✅ | ❌ |
| 横截面 N 标的同时持仓、long/short 权重 | ⚠️ 靠多 pair 槽位拼 | ✅ 原生(权重面板) |
| 反前瞻 / Deflated Sharpe / purged-embargo / crowding 闸门 | ❌ | ✅(4 道闸门) |

两边各有一块对方没有的:freqtrade 强在**逐笔交易质量画像**,我们强在**横截面 + 研究纪律**。本页的提案就是把前者那块以最低成本搬过来,而不丢后者。

---

## 2. freqtrade 的成交假设 vs 我们的成本模型

freqtrade 在 "Assumptions made by backtesting" 里把成交规则写得很显式(verified 引文):

1. **无滑点,但受 K 线高低约束**:"All orders are filled at the requested price (no slippage) as long as the price is within the candle's high/low range"。
2. **信号出场在下一根开盘**:"Exit-signal exits happen at open-price of the consecutive candle" —— 即 **fill-on-next-candle**,天然防"用当根收盘信号当根成交"的前瞻。
3. **手续费进所有盈亏**:"All profit calculations include fees";order 成本 `Order.cost = amount * price * (1 + fee)`,进出各算一次。
4. **止损/ROI 的优先级**:同一根 K 线内 "Stoploss is evaluated before ROI";"Exit-signal is favored over Stoploss"。止损成交假设有个诚实的坑:"Stoploss exits happen exactly at stoploss price, even if low was lower, but the loss will be 2 \* fees higher" —— 即止损按止损价成交,**乐观**(真实会有缺口穿透)。
5. **历史限额未知**:动态 pairlist、交易所最小下单量等历史信息缺失,会高估可交易性。

对照我们这边:

- 我们的成本是 `turnover × cost`,其中 `cost` 可以是 flat float 也可以是 **realistic 面板**(`backtest/costs.py`,verified):Corwin-Schultz 高低价差(`corwin_schultz_spread_bps`)+ 平方根冲击(`sqrt_impact_bps`,随 AUM/参与率变化)。**这一块我们其实比 freqtrade 更细**:freqtrade 默认零滑点 + 固定 fee,我们已经有 per-(date,asset) 的价差 + 冲击估计。
- 我们**已经有 fill-on-next-candle 的等价物**:`signal_fn(...).shift(1)`(verified)—— 权重滞后一天再吃收益,等价于"今天的信号明天才生效"。
- 我们**缺的是 freqtrade 那种"K 线内路径"假设**:止损/ROI 在当根高低区间内触发、出场原因区分。因为我们是日频权重、没有"一笔"的生命周期,所以止损这种**路径依赖(intrabar)**的事件我们现在表达不了。这是范式差异,不是 bug —— 但如果要支持单标的择时的真实止损,得靠事件式引擎 `NautilusEngine`(`engine_for("e2e")`,见 [advanced.md 候选 1](advanced.md));声明式出场规则的纯模拟器已在 `strategy.exits`。

**小结**:成本真实度上我们不输甚至更强;我们缺的是**逐笔出场逻辑(止损/ROI/trailing)和它带来的路径依赖**,以及 freqtrade 把假设写成一张显式清单的那种**文档纪律**。

---

## 3. 能借鉴 / 复刻的(具体提案)

> ⚠️ 本节代码均为**提案草图**,非现有代码。

### 提案 ①(主推):从权重矩阵派生一张"交易清单",解锁交易质量指标

**这是本页最高杠杆、最该做的一件。** 我们不需要重写成事件驱动引擎,就能拿到 freqtrade 那批指标 —— 因为**一张交易清单可以从权重面板纯函数地派生出来**:某个标的权重从 0(或某值)变到另一个值,就是一笔隐含的买/卖;权重回到 0 或反向,就是平仓。把"建仓→平仓"之间连成一段,记下进出价、持仓天数、累计盈亏,就是一笔 trade。

**接口形状**(一条新缝,窄接口、藏住派生逻辑):

```python
# backtest/trades.py  —— 提案,非现有代码
from dataclasses import dataclass

@dataclass
class Trade:
    asset: str
    open_date: pd.Timestamp
    close_date: pd.Timestamp
    open_price: float
    close_price: float
    side: str            # "long" / "short"(权重符号)
    bars_held: int
    gross_return: float  # (close/open - 1) * sign
    cost: float          # 这笔进出的换手成本(从 dw × cost 归集到该段)
    net_return: float

def trades_from_weights(
    weights: pd.DataFrame,        # dates × assets,已 shift(1) 后的实际持仓
    close: pd.DataFrame,
    cost: pd.Series | pd.DataFrame,
) -> list[Trade]:
    """把权重面板拆成逐笔交易:对每个 asset,权重的非零段 = 一笔持仓。
    权重变号或回零 = 平上一笔、可能开下一笔。成本按段内 |Δw| 归集。"""
    ...

def trade_stats(trades: list[Trade]) -> dict[str, float]:
    """freqtrade 那批派生统计 —— 纯 group-by。"""
    wins = [t for t in trades if t.net_return > 0]
    losses = [t for t in trades if t.net_return < 0]
    gross_win = sum(t.net_return for t in wins)
    gross_loss = -sum(t.net_return for t in losses)
    n = len(trades) or 1
    return {
        "n_trades": len(trades),
        "win_rate": len(wins) / n,
        "profit_factor": gross_win / gross_loss if gross_loss else float("inf"),
        "expectancy": sum(t.net_return for t in trades) / n,
        "avg_bars_held": sum(t.bars_held for t in trades) / n,
        "avg_win": gross_win / (len(wins) or 1),
        "avg_loss": gross_loss / (len(losses) or 1),
    }
```

**接进哪里**:在 `_oos_returns` 已经算出 `w_test` 的地方顺手调一次 `trades_from_weights`,把 `list[Trade]` 挂进 `ExperimentResult.detail`(或 `BacktestResult.trades`,该字段已存在,见 `metrics.py:15`),`trade_stats` 进 summary。**不改任何回测逻辑、不改闸门** —— 纯增量派生。

**为什么这是好缝(删除测试)**:删掉 `trades_from_weights`,胜率/盈亏比/期望就只能在每个研究脚本里手搓 group-by → 它把"权重→逐笔→质量指标"这段复杂度集中到一个窄接口背后。**locality 高、杠杆高。**

**诚实标注边界**:权重派生的 trade 是**会计意义上的逐笔**(权重段),不是 freqtrade 那种带 intrabar 止损路径的逐笔。一个权重从 0.1 缓慢调到 0.05 算不算"一笔"?需要定义(建议:**符号不变的连续非零段 = 一笔**,段内加减仓只调整 amount/成本,不切笔)。这个定义要写进测试当 spec(对齐 seams.md 的"测试即契约")。

```mermaid
flowchart TB
    subgraph BEF["Before:只有组合曲线"]
        W1["权重面板"] --> P1["组合日收益"] --> M1["sharpe / dd"]
    end
    subgraph AFT["After:同一权重面板,多派生一张清单"]
        W2["权重面板"] --> P2["组合日收益"] --> M2["sharpe / dd"]
        W2 --> TL["trades_from_weights<br/>→ list[Trade]"]
        TL --> S2["win rate · profit factor<br/>expectancy · duration"]
    end
```

### 提案 ②:借鉴 freqtrade 的成交假设,把成本/成交规则写成显式清单

我们的成本模型(Corwin-Schultz + 平方根冲击)其实比 freqtrade 强,但**假设是隐式的**(散在 `shift(1)`、`dw`、`fee` 里)。借鉴 freqtrade 把假设列成一张清单的纪律:

- **显式化 fill-on-next-candle**:把 `signal_fn(...).shift(1)` 这条"今天信号明天成交"写进文档和测试,说明它就是我们的 next-candle 假设。
- **把 [advanced.md 候选 3](advanced.md) 的 `CostModel` Protocol 提拔为显式缝**,让"成本假设"成为一等公民:`CostModel.cost(weight_change, bars) -> Series`,flat / realistic 是两个适配器。freqtrade 把 fee/slippage 写在 assumptions 页,我们应把成本假设写在 `CostModel` 接口旁。
- **可选**:对单标的择时(世界 A),若要 freqtrade 式的真实止损,必须走事件式引擎 `NautilusEngine`(`engine_for("e2e")`),因为止损是 intrabar 路径依赖,向量化权重表达不了;声明式出场(ROI/止损/移动止损)的纯模拟器是 `strategy.exits.simulate_exits`。**不要**在横截面路径里硬塞止损 —— 那会污染 chokepoint。

### 提案 ③:更丰富的 summary 报表

freqtrade 的回测报表把 equity 指标和交易质量指标并列展示。我们 `BacktestResult.summary()`(verified)现在只吐 equity 派生的 6 个标量。提案:有了 ① 之后,把 `trade_stats` 合并进 summary,并在 `run_experiment` 的 ledger 里多记几列(`win_rate`、`profit_factor`、`expectancy`、`n_trades`),让**跨运行记忆(ledger)**也能按这些维度回看历史实验。这是 ① 的自然延伸,几乎零额外成本。

**工作量评估**:① 约 100~150 行 + 一个测试文件(以权重段定义为 spec),是**独立、增量、不碰闸门**的一刀,性价比最高;② 是文档纪律 + 复用已设计好的 `CostModel` 提案;③ 是 ① 落地后的几行拼装。建议顺序 ① → ③ → ②。

---

## 4. 不该照搬的(守住差异化)

freqtrade 是为**单标的 / 单策略 / 实盘 bot** 优化的,有几处我们**刻意不学**:

1. **单标的、无横截面**:freqtrade 的世界是"一个 pair 一条信号线",横截面靠多 pair 槽位拼凑,**没有 long/short 权重、没有横截面中性化**。我们的研究主战场是 N 标的权重面板(BAB / 残差动量 / 价值),这是我们的**核心差异化**,不能为了逐笔清单退回单标的。提案 ① 正是"在保留横截面范式的前提下"补上逐笔视角,而不是反过来。
2. **无反过拟合闸门**:freqtrade 有 hyperopt 但**没有 Deflated Sharpe / purged-embargo / truncation 反前瞻 / crowding** 这套研究纪律(verified:它的文档主推 dry-run 验证,而非多重检验 haircut)。这套闸门(`experiment/gates.py`)是我们最该守住的东西 —— 它把"看起来 alpha 其实是数据/过拟合假象"挡在门外。**绝不能**为了对齐 freqtrade 的报表而绕过闸门。
3. **intrabar 止损/ROI 的乐观假设**:freqtrade 自己承认止损"按止损价成交,即使 low 更低"——这是**乐观偏差**。我们若引入止损,要走事件式引擎并诚实建模缺口穿透,而不是照抄它的乐观近似。
4. **per-trade 回调全家桶(custom_stoploss / adjust_trade_position / DCA / 部分平仓)**:这些是为**单标的实盘精细化**设计的,对横截面因子研究是过度工程。我们的"组合构造"该走 [PortfolioConstructor 缝](advanced.md)(vol-target / 换手带),而不是 per-trade 回调。**别犯 `Factor` 那种"占了生态位却没干活"的错** —— 不要为了像 freqtrade 而引入一堆用不上的回调钩子。

---

## 5. 一句话给程序员

**该借的就一件大事:`trades_from_weights` —— 用一个纯函数把我们已有的权重面板拆成逐笔交易,白捡 win rate / profit factor / expectancy / 持仓时长,且不动回测逻辑、不动闸门。** 成交假设上我们已经更强(Corwin-Schultz + 平方根冲击 vs freqtrade 的零滑点固定 fee),只需把假设写成显式清单。**绝不照搬的是它的单标的范式和"无反过拟合闸门"** —— 那正是我们相对它的护城河。

下一步想落地提案 ①,就把"权重段 = 一笔"的定义敲成测试 spec,然后实现 `backtest/trades.py`。
