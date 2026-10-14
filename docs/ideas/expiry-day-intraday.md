# Expiry-day 日内结构（ETF 5m）

## 这是什么（一句话）

在美股月度期权到期日（每月第三个周五）附近，用 5 分钟粒度看流动性 ETF（如 SPY）是否有可交易的尾盘结构效应。

## 背后的知识点

到期日附近对冲与滚动会改变短时供需。若毛利盖不住点差的两倍，就不是可交易 edge（成本墙）。

## 我们实测的结果

见 `research/expiry_day_intraday_e2e.py` + ledger family `expiry_day_intraday`。

| 检查 | 结果 |
| --- | --- |
| 成本墙（尾盘 \|ret\| vs 2× half-spread） | 13.23 bps > 2.00 bps → **墙过**（毛利名义上盖住点差） |
| long 臂 | **REJECT** Sharpe **+0.185** |
| short 臂 | **REJECT** Sharpe **−0.449** |

收据：`research/expiry_day_intraday_results.json`；ledger：exp_id `expiry_day_long` / `expiry_day_short`（canonical ledger 在 `$QUANT_LEDGER`，ADR-0009；仓库内镜像 `research/ledger_snapshot.parquet`，两行 `n_trials` 2、DSR 0.36 / 0.19）。

---

## 深入讲解：到期日效应、成本墙与日内代理

### 1. 为什么盯「第三个周五」

美股股票期权与许多指数期权的标准月度到期落在**每月第三个周五**（假期顺延规则见 `research/pods/_shared/expiry_calendar.py`，2026-08 qs-6yyk.12 从 `quant.alpha` 迁出，REJECT 后无 src 消费者）。到期附近：

- 做市商与对冲盘调整 delta/gamma；
- 部分结构化产品与滚动单在尾盘集中；
- 流动性好的 ETF（SPY）常被当作对冲工具，短时供需可能扭曲。

民间故事包括「到期日尾盘漂移 / pin risk」。故事要变成策略，必须：可交易日历 + 真实点差 + 样本外闸门。

### 2. 成本墙（cost wall）在本票里的定义

先问：**平均绝对波动是否大到付得起摩擦？**

\[
\mathbb{E}[|r_{\text{last hour}}|] \;\ge\; 2 \times \text{half-spread}
\]

过墙只说明「不是立刻被点差碾死」，**不**等于有方向性 alpha。本票墙过、方向闸 REJECT——典型「有波动、无稳健 edge」。

### 3. 日频权重为何只是粗代理

理想检验是 5m（或更细）`session_aware` 引擎：只在尾盘窗持仓、按 bar 计费。本 e2e 用到期日日历 + 日频信号代理尾盘结构，会：

- 低估真正的日内换手与滑点路径；
- 也可能高估「拿住到收盘」的可实现性。

因此 REJECT 应读成：**在当前代理与成本假设下不可部署**；若未来上 bar 级引擎，应开新票并重新付 `n_trials`，不要把本 ledger 行「翻案」成 PASS。

### 4. Long / short 不对称

Long +0.185 / short −0.449：若存在任何结构，也不是对称可交易的「到期日因子」。短边更差常见于 ETF 借券与尾盘买入偏置。不要平均两臂假装中性。

### 5. 和多重检验、数据深度

OpenBB/yfinance 类 5m 往往只有约 60 日深度；本票走 EODHD/fornax 归档以拉长样本。即便如此，月度到期事件一年仅 ~12 个，有效独立样本少——DSR 对「扫了多种窗/方向」很敏感。诚实做法是预注册少量臂（本票 long/short），而不是穷举分钟偏移。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [想法库总览](index.md) · [catalog · 微观结构](../catalog/08-microstructure-intraday.md) |
| 下游 | [研究总账](../research-log.md) · [跑一个实验](../guides/run-an-experiment.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [playbook](../playbook.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [日内双引擎对照](../reference/intraday-strategy-report.md)
- **证据:** ledger `expiry_day_*`;闸门 [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
