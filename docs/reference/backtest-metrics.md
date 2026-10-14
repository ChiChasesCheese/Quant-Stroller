# 回测与绩效指标大全

freqtrade 级别的回测报告会打印几十个数字,这里把每个拆开:**含义 + 公式 + 直觉 + 怎么读 + 陷阱**。速查用 [指标](metrics.md);配合 [验证方法论](validation-methodology.md)。
>
> **符号约定**:$r_t$ = 每期(bar)收益,$N$ = 期数或交易笔数(按上下文),$P$ = 年化频率(日频 252,crypto 365),$E_t$ = 第 $t$ 期权益(equity)。带 $^*$ 的指标 **我们当前未计算**,文中标 "⚠️ 我们缺,应补" 并给出补法。
>
> **一个贯穿全文的根本区别**:freqtrade 是 **逐笔成交(trade-list)** 回测器 —— 它知道每一笔交易的开仓价、平仓价、持仓时长、盈亏。它的胜率 / 盈亏比 / 期望值 / 平均持仓时长 全部从这张 **交易清单** 算出来。而本框架的 `run_experiment` 是 **权重序列(weight-based)** 回测:它产出的是一条 **权益曲线 + 每期收益**,并不显式生成 "一笔交易从 A 进 B 出" 的清单。**所以凡是需要交易清单的指标,我们当前一律缺**(下方逐个标注;另有 agent 正在研究如何给 `run_experiment` 加 trade-list 输出)。从权益曲线能算的(收益 / 风险调整 / 回撤 / 统计显著性),我们大多已有或易补。
>
> **复核更新(2026-10)**:上段「一律缺」已过时。trade-list 已落地 —— `quant.portfolio.core.trades_from_weights`
> 把 OOS 权重面板切成逐笔(同号非零连续段;列 `ticker, entry_date, exit_date, direction, pnl, bars`),
> `quant.backtest.trades.trade_stats` 聚合出 `n_trades / win_rate / profit_factor / expectancy / avg_bars / best / worst`,
> `run_experiment` 每次都算并写入 ledger 的 `trade_*` 列(另有 `monte_carlo_trade_paths` 做逐笔 bootstrap)。
> `compute_metrics` 也已补上权益曲线类 `max_drawdown_duration / best_day / worst_day / avg_daily_return / win_day_pct`。
> 下文各节的「⚠️ 缺」标注按此逐条修正;仍缺的只剩 SQN、Expectancy Ratio、连胜/连亏、多空拆分、W/L 分开的持仓时长等。

---

## 一、收益类(Returns)

绝对赚了多少。**不扣风险**,永远不要单看 —— 一个 Sharpe 0.2 的策略也能靠加杠杆把总收益做得很漂亮。

### 总收益率 Total Profit %

策略全程的累计百分比收益。

$$\text{TotalReturn} = \frac{E_{\text{end}}}{E_{\text{start}}} - 1 = \frac{\text{期末权益} - \text{期初权益}}{\text{期初权益}}$$

- **直觉**:本金滚成了多少。`+150%` = 翻了 2.5 倍。
- **怎么读**:必须和 **时间跨度** 和 **MaxDD** 一起看。10 年 +150% 很普通(≈9.6%/年),1 年 +150% 才惊人。
- **陷阱**:跨度不同的策略不能直接比总收益 —— 用 CAGR。且总收益对 **路径** 不敏感:`+150%` 可能是一路平稳上行,也可能中途 -60% 再涨回来(后者根本拿不住)。
- **我们有**:`compute_metrics` 的 `total_return`。

### 绝对盈利 Absolute Profit

以计价货币计的净盈利额。$\text{AbsProfit} = E_{\text{end}} - E_{\text{start}}$。freqtrade 里 `Final balance = Starting balance + Absolute profit`。

- **直觉**:落袋多少钱(USDT / USD)。
- **陷阱**:绝对额受 **起始资金** 和 **下注规模** 影响,跨策略不可比;它是给人看 "这个回测赚了多少钱" 的,不是评价指标。
- **我们**:权益曲线两端相减即得(等价于 `total_return × 起始资金`)。

### CAGR(复合年化增长率)

把总收益摊成 "平均每年涨多少"(几何平均)。

$$\text{CAGR} = \left(\frac{E_{\text{end}}}{E_{\text{start}}}\right)^{1/Y} - 1,\quad Y = \text{年数}$$

- **直觉**:消除了时间跨度差异的 "年化收益"。是跨策略比收益的 **正确** 标尺。
- **怎么读**:股票多头长期基准 ≈ 7–10%。一个声称有 alpha 的策略 net CAGR 应明显高于买入持有,否则不如躺平。
- **陷阱**:几何而非算术 —— 中途一次 -50% 需要 +100% 才扳平,CAGR 已经把这种复利惩罚算进去了,但它 **完全不反映波动/回撤**。单看 CAGR 高会忽略它是靠剧烈颠簸换来的。务必配 Calmar / MaxDD。
- **我们有**:`compute_metrics` 的 `cagr`。

### 平均日盈利 Avg. Daily Profit

$\text{AvgDailyProfit} = \dfrac{\text{TotalProfit}}{\text{回测天数}}$。freqtrade 直接报。

- **直觉**:平均每天赚百分之几 —— 给高频/日内策略一个手感。
- **补法**:权益曲线按日重采样后 `daily_returns.mean()`,或总收益 / 日历天数。一行代码即可。
- **陷阱**:用 **日历天数** 还是 **交易日**?freqtrade 用日历天(含周末,对 crypto 合理)。股票应除以交易日,否则系统性低估。
- **我们有**:`compute_metrics` 的 `avg_daily_return`(每 bar 收益均值;bar 即交易日)。

### 市场变化 Market Change

回测期内 **所有标的** 第一根到最后一根 K 线涨跌幅的平均。

$$\text{MarketChange} = \frac{1}{n}\sum_{i=1}^{n}\left(\frac{P^{(i)}_{\text{last}}}{P^{(i)}_{\text{first}}} - 1\right)$$

- **直觉**:**被动持有这一篮子** 的基准收益。策略的总收益必须和它比 —— 牛市里 +80% 听着好,但如果 Market Change 是 +120%,你其实 **跑输了大盘还瞎折腾**。
- **怎么读**:`策略收益 − MarketChange > 0` 才说明择时/选股有正贡献(这是粗略 alpha 的雏形)。
- **陷阱**:它是 **等权、买入持有** 的简化基准,没扣费、没考虑你实际的多空敞口;严格的 alpha 要做 beta 中性化回归,不能只减 MarketChange。
- **我们**:对应概念是 [验证方法论](validation-methodology.md) 里 "对比 buy-and-hold 基准"。可补成报告项。

### 每日 / 每周 / 每月平均交易数 · Total/Daily Avg Trades

$\text{DailyAvgTrades} = \dfrac{\text{总交易数}}{\text{回测天数}}$。

- **直觉**:策略多 "勤快"。换手的代理变量 —— 交易越频繁,成本越吃利润。
- **怎么读**:配 [成本稳健性](validation-methodology.md)。日均几十笔的策略必须在 2× 成本下重测,否则真实环境会被手续费磨平。
- **陷阱**:~~我们当前没有交易计数~~ —— 已有:`trade_stats` 的 `n_trades`(ledger `trade_n_trades`,从权重重建的逐笔),日均 = 它 / 天数。**换手率** $\sum_i|w_{i,t}-w_{i,t-1}|$ 也随每次判决记入 ledger `turnover_ann`(见 [metrics.md](metrics.md))。

### 平均下注额 / 总成交量 · Avg. stake / Total trade volume ⚠️ 需交易清单

平均每笔投入资金、以及为达成上述盈利在交易所累计成交的名义额。

- **直觉**:容量(capacity)与冲击成本的感知 —— 总成交量越大,滑点/冲击越不可忽视。
- **陷阱**:回测假设无限流动性;真实成交量大到一定程度会自我冲击价格。我们暂无此项,但容量是上线前必须人工评估的。

### 最佳 / 最差标的 · Best / Worst Pair ⚠️ 需逐标的拆分

整个组合里 **总收益最高 / 最低** 的标的及其收益。

- **直觉**:利润集中度。如果总盈利 90% 来自一个标的 → 不是策略好,是赌中了一只票。
- **怎么读**:最佳与次佳差距巨大 = 危险信号,严重依赖单点。配 [验证方法论](validation-methodology.md) "headline 用 basket 不用单标的精选"。
- **陷阱**:这是 **事后赢家偏差** 的高发区。"我的策略在 NVDA 上 Sharpe 1.3" 是选择偏差,不是 alpha。

### 多 / 空 拆分 · Long / Short profit ⚠️ 需交易清单

按方向拆的交易数、收益率、绝对收益。

- **直觉**:盈利到底来自做多还是做空。一个 "市场中性" 策略若 95% 利润来自多头,本质是变相 beta。
- **陷阱**:牛市里多头腿天然赚钱,会掩盖空头腿其实在亏。必须分开看两条腿各自是否有 alpha。

---

## 二、风险调整类(Risk-adjusted,核心)

**每承担一份风险赚多少**。这是评价策略的主战场。freqtrade 注明它的 Sharpe/Sortino/Calmar 默认基于 **closed trades(已平仓交易)** 的收益序列,另有一套基于 **daily wallet balance(每日钱包余额,含未实现盈亏)** 的版本 —— 两者口径不同,见文末陷阱。

### Sharpe 比率

每单位 **总波动** 的超额收益,再年化。

$$\text{Sharpe} = \frac{\bar r - r_f}{\sigma_r}\sqrt{P}$$

$\bar r$ 平均每期收益,$\sigma_r$ 其标准差,$r_f$ 无风险利率(回测里常设 0)。

- **直觉**:坐过山车换来的收益值不值。本框架最看重的 **单一数字**。
- **怎么读**:< 0.5 平庸;≈1 不错;≥2 **先别高兴,警惕过拟合 / 数据泄漏 / 成本没扣**。真实可交易的、扣完成本的 Sharpe 长期 ≥1 已经很强。
- **陷阱**:① 用标准差当风险,**把上涨波动也当成坏事** → 用 Sortino 互补;② 假设收益近正态,**肥尾会让它系统性高估**;③ 它 **会被多重检验稀释** —— 扫 100 组参数挑最高 Sharpe,那个数一大半是运气 → 必看 Deflated Sharpe;④ 年化因子 $\sqrt P$ 必须和数据频率匹配,crypto 用 365 不是 252。
- **我们有**:`compute_metrics` 的 `sharpe`($r_f=0$)。

### Sortino 比率

只惩罚 **下行** 波动的 Sharpe。

$$\text{Sortino} = \frac{\bar r - r_f}{\sigma_{\text{down}}}\sqrt{P},\quad \sigma_{\text{down}} = \sqrt{\frac{1}{N}\sum_{r_t<\tau}(r_t-\tau)^2}$$

$\tau$ 是目标收益(通常 0),分母只对 **跌的那些期** 算波动。

- **直觉**:涨得猛不该算 "风险"。投资者怕的是亏,不是赚太多。
- **怎么读**:`Sortino > Sharpe` 说明收益分布 **右偏**(小亏多次、大赚几次,好);`Sortino < Sharpe` 说明左偏(暗藏崩盘尾,危险)。
- **陷阱**:下行样本天然更少,$\sigma_{\text{down}}$ 估计 **噪声更大**,短样本下 Sortino 不稳定。我们的实现里若没有下行样本则返回 0(而非无穷)。
- **我们有**:`compute_metrics` 的 `sortino`。

### Calmar 比率

年化收益相对 **最大回撤** 的比。

$$\text{Calmar} = \frac{\text{CAGR}}{|\text{MaxDD}|}$$

- **直觉**:用 "最惨那次缩水" 当风险尺,衡量 **拿不拿得住**。回撤是逼人割肉离场的真实痛感,比标准差更贴近行为现实。
- **怎么读**:≥1 可接受,≥3 优秀。
- **陷阱**:MaxDD 是 **单点极值**,只由历史上最深那一次决定,**统计噪声极大**、对样本期高度敏感(多跑一个崩盘月就可能腰斩)。**本仓库经典反例**:vol-managed 卖点就是高 Calmar(压低回撤),但 Sharpe 没动 —— 一旦只盯 Calmar 就会被这种 "降回撤但没真加 alpha" 的包装骗过去。
- **我们有**:`compute_metrics` 的 `calmar`。

### SQN(系统质量数,Van Tharp)⚠️ 需交易清单

衡量交易系统质量,本质是 **逐笔盈亏的 t 统计量**。

$$\text{SQN} = \sqrt{N}\cdot\frac{\overline{R}}{\sigma_R}$$

$N$ = 交易笔数,$R$ 为每笔交易的盈亏(freqtrade 用 profit_ratio),$\overline R$ / $\sigma_R$ 是其均值 / 标准差。

- **直觉**:几乎是 Sharpe 的 "逐笔交易版" —— 但乘的是 $\sqrt N$(笔数),所以 **交易越多、单笔越稳,SQN 越高**。它同时奖励 "每笔期望为正" 和 "样本量大"。
- **怎么读**(Van Tharp 经验值):< 1.6 差;1.6–2.0 平均;2.0–3.0 好;3.0–5.0 优秀;> 5 极佳(也要疑过拟合)。
- **陷阱**:① 需要交易清单 —— 清单已有(`trades_from_weights`),但 **SQN 本身尚未计算**;② $\sqrt N$ 会让 **高频但每笔极薄** 的策略刷出虚高 SQN,而这种策略最怕成本;③ 和 Sharpe 一样假设盈亏近正态,肥尾失真。
- **补法**:有了 trade-list 后,`sqrt(len(trades)) * trades.pnl.mean() / trades.pnl.std()`。

---

## 三、回撤类(Drawdown)

**从高点跌下来有多惨、多久**。决定一个策略现实中 **拿不拿得住** —— 数学上 +200% 但中途 -70% 的策略,真人早就割肉了。

### 最大回撤 Max Drawdown(账户 % / 水下)

权益从历史峰值跌到之后谷底的最大百分比跌幅。freqtrade 的 "Max % of account underwater" 即此。

$$\text{MaxDD} = \min_t\left(\frac{E_t}{\max_{s\le t}E_s} - 1\right)$$

- **直觉**:最坏情况下,从最风光时缩水百分之几。`-30%` = 账户一度只剩峰值的 70%。
- **怎么读**:**本框架验收硬线 ≤ 30%**(超过则现实拿不住)。散户痛阈更低(-20% 多数人就崩)。
- **陷阱**:① 它只看 **一个** 最深点,极度依赖样本期 —— 没覆盖 2008/2020 的回测,MaxDD 必然偏乐观;② 回测的 MaxDD 几乎总比实盘小(实盘有滑点、流动性枯竭、强平);③ 看 MaxDD 必须配 **回撤时长**,-30% 一周收回 ≠ -30% 趴两年。
- **我们有**:`compute_metrics` 的 `max_drawdown`。

### 绝对回撤 Absolute Drawdown

以金额计的最大回撤(峰值权益 − 谷底权益),及对应百分比。freqtrade 同时报绝对额和峰谷两点的资金。

- **直觉**:最深那次亏了 **多少钱**。与百分比互补 —— 百分比给比例感,绝对额给痛感。
- **陷阱**:绝对额随本金缩放,跨策略不可比;评价用百分比版。
- **我们**:`(peak - trough)` 从权益曲线直接得。

### 回撤区间起止与时长 Drawdown start/end · Duration(时长已有,起止仍缺)

最大回撤的 **开始日期、结束(恢复)日期、持续时长**,以及起止两点的权益。

- **直觉**:**水下待了多久**。回撤的深度伤本金,时长 **熬心态** —— 趴在水下两年没人扛得住,会在最差点割肉。
- **怎么读**:健康策略回撤能在数月内恢复;若某次回撤跨越整个样本后段还没回来,说明策略可能已经失效(alpha 衰减)。
- **陷阱**:"恢复" 定义为权益重回前高;若回测在水下时结束,这次回撤的时长是 **被截断的下界**,真实可能更长。
- **补法**:对 drawdown 序列找最深点,向前回溯到上一个峰、向后找首次回到该峰的点,差即时长。从权益曲线纯几何可算。
- **我们有**:`compute_metrics` 的 `max_drawdown_duration` —— **最长一段水下** 的 bar 数(不一定是最深那次回撤;结尾未恢复按截断下界计)。起止日期与峰谷权益仍未输出。

### 最高 / 最低钱包余额 Min/Max balance

回测全程权益(含未实现盈亏)的最低与最高点。

- **直觉**:账户经历过的极值。最低点给 "最坏时账上还剩多少" 的体感(关乎保证金/强平距离)。
- **我们**:`equity.min()` / `equity.max()`,易补。

---

## 四、交易质量类(Trade quality)⚠️ 整组都需交易清单

> ~~这一整组 freqtrade 全有、我们当前全缺~~ —— **已部分补齐**:`run_experiment` 用 `trades_from_weights` 从 OOS 权重重建逐笔清单,
> `trade_stats` 给出 `n_trades / win_rate / profit_factor / expectancy / avg_bars / best / worst`(ledger `trade_*` 列)。
> 注意这是 **权重序列重建** 的逐笔(同号非零连续段),不是撮合成交记录;NautilusEngine 产出的真成交清单走同一 `trade_stats`。
> 下面标注各指标是否已覆盖。

### 胜率 Win% · 胜/平/负 Wins-Draws-Losses

盈利交易占比。$\text{WinRate} = \dfrac{\#\text{wins}}{\#\text{trades}}$(平局指收益 ≈ 0 的交易,如恰好打平的止盈/止损)。

- **直觉**:多大比例的交易赚钱。
- **怎么读**:**高胜率 ≠ 赚钱**。趋势策略常 35% 胜率却盈利(靠少数大赢);均值回归常 70% 胜率却可能亏钱(靠大量小赢,被几次大亏吃光)。**胜率必须和盈亏比一起读**(见期望值)。
- **陷阱**:单看胜率是新手最大误区。90% 胜率配 "每次小赚、偶尔巨亏" 是经典爆仓型(卖期权式收益)。
- **我们有**:`trade_stats` 的 `win_rate`(平局不单列)。

### 盈亏比因子 Profit Factor

所有盈利交易的总盈利 ÷ 所有亏损交易的总亏损(取绝对值)。

$$\text{PF} = \frac{\sum_{\text{wins}}\text{profit}}{\left|\sum_{\text{losses}}\text{loss}\right|}$$

- **直觉**:赚的钱是亏的钱的几倍。`PF = 1` 不赚不亏(未扣费时);`PF = 2` 每亏 1 块赚 2 块。
- **怎么读**:扣费后 > 1.3 可用,> 2 很好。
- **陷阱**:① 对 **单笔异常大盈利极度敏感** —— 一笔肥尾大赢能把 PF 从 1.1 抬到 2.0,删掉它就垮,务必看去掉最大盈利后还剩多少;② 不含交易笔数信息,3 笔的 PF=3 毫无统计意义;③ 未扣费的 PF 具有欺骗性。
- **我们有**:`trade_stats` 的 `profit_factor`(无亏损笔 → `+inf` 哨兵)。

### 期望值 Expectancy(及 Expectancy Ratio)

**平均每笔交易的盈亏**(freqtrade 以计价货币 / 比率两种口径报)。

$$\text{Expectancy} = W\cdot\overline{\text{win}} - L\cdot\overline{\text{loss}}$$

$W$/$L$ = 胜率/败率,$\overline{\text{win}}$/$\overline{\text{loss}}$ = 平均盈利/平均亏损(均取正)。**期望比率** 把它无量纲化(freqtrade 定义):

$$\text{ExpectancyRatio} = \left(1 + \frac{\overline{\text{win}}}{\overline{\text{loss}}}\right)\cdot W - 1$$

其中 $R = \overline{\text{win}}/\overline{\text{loss}}$ 是 **盈亏比(risk-reward)**。

- **直觉**:期望值把 **胜率** 和 **盈亏比** 合成一个数 —— 这才是 "这套系统每按一次按钮平均赚多少" 的诚实答案。`Expectancy > 0` 是策略能赚钱的 **最低门槛**。
- **怎么读**:期望比率 > 0 即正期望;它等价于 "每承担 1 单位平均亏损,期望净赚几单位"。是比胜率/PF 都更完整的单笔质量度量。
- **陷阱**:① 仍是 **历史平均**,不保证未来分布不变;② 受平均盈利里的 **极端值** 影响(同 PF);③ 正期望但单笔金额极小的策略,真实成本可能把它打成负 —— 必须看 **net** 期望。
- **我们有**:`trade_stats` 的 `expectancy`(逐笔 `pnl` 均值,与上式等价);**Expectancy Ratio 未算**。

### 最佳 / 最差单笔 Best / Worst Trade

历史上盈利最多 / 亏损最多的单笔交易(%)。

- **直觉**:策略的 "运气上下限"。
- **怎么读**:**Best Trade 占总利润比重过高** = 危险(利润靠一两笔肥尾,不可复制)。Worst Trade 给止损纪律是否有效的体感 —— 若远超你设的止损,说明有跳空/滑点击穿风险。
- **陷阱**:把 Best Trade 当成 "策略实力" 是错觉,它常是不可重复的运气。
- **我们有**:`trade_stats` 的 `best` / `worst`(逐笔 `pnl` 极值)。

### 平均持仓时长 Avg. Duration(盈利 / 亏损分别)

每笔交易从开到平的平均时长,freqtrade 还分 **盈利交易** 与 **亏损交易** 各自的 min/max/avg。

- **直觉**:策略的时间尺度(日内 / 波段 / 趋势)。
- **怎么读**:**赢家持仓 < 输家持仓** 是危险信号 —— 典型 "截断盈利、死扛亏损"(cut winners short, ride losers),与 "让利润奔跑、快速止损" 的纪律相反,往往预示尾部爆仓。健康策略通常赢家持仓 ≥ 输家。
- **陷阱**:平均会被极端持仓拉偏,看中位数更稳。
- **我们**:`trade_stats` 的 `avg_bars`(全部交易的平均持仓 bar 数);**盈利 / 亏损分开的时长仍缺**。

### 最大连胜 / 连亏 Max Consecutive Wins / Losses

最长的连续盈利 / 亏损交易串。

- **直觉**:**连亏串** 决定你心理和资金能不能熬过低谷 —— 即使正期望策略,8 连亏也足以让人在最差点放弃。
- **怎么读**:用它做心理预案和仓位管理(连亏期的资金曲线斜率)。
- **陷阱**:历史最长连亏几乎总比未来会遇到的 **短**(样本有限),实盘要按更长准备。

### 最佳 / 最差交易日 · 胜/平/负天数 Best/Worst Day · Days win/draw/lose

按 **日** 聚合的最佳/最差收益,以及盈利/打平/亏损的天数分布。

- **直觉**:把交易粒度换成日历粒度看波动 —— 对 "每天盯盘的人" 的心理体验更直接。
- **我们**:这组从 **日权益曲线** 就能算(无需交易清单!)。`daily_returns` 的 max/min 和正负计数即得 —— **已补**:`compute_metrics` 的 `best_day` / `worst_day` / `win_day_pct`(正收益 bar 占比;平/负天数未分开)。

---

## 五、统计显著性类(防自欺)

> 上面所有指标都是 **点估计**,不告诉你 "这是真本事还是运气"。这一组回答:**给定样本长度和我试了多少次,这个结果有多可信。** 这是工业级研究和玩具回测的分水岭,也是本框架 `run_experiment` 的 **强制闸门**。

### 概率夏普 PSR(Probabilistic Sharpe Ratio)

"真实 Sharpe 超过基准 $SR^*$ 的概率",考虑了样本长度和收益非正态。

$$\text{PSR}(SR^*) = \Phi\!\left(\frac{(\widehat{SR}-SR^*)\sqrt{N-1}}{\sqrt{1-\gamma_3\widehat{SR}+\frac{\gamma_4-1}{4}\widehat{SR}^2}}\right)$$

$\gamma_3,\gamma_4$ = 收益的偏度/峰度,$\Phi$ = 标准正态 CDF。

- **直觉**:同样的 Sharpe,**样本越长、收益越不肥尾,越可信**。PSR 把这两件事量化成一个概率。
- **怎么读**:PSR > 0.95 才算 Sharpe 显著异于基准。
- **陷阱**:基准 $SR^*$ 取 0 时只回答 "Sharpe 显著 > 0",**没扣多重检验** —— 那是 DSR 的活。
- **我们有**:`quant.experiment.stats.probabilistic_sharpe_ratio`。

### 紧缩夏普 DSR(Deflated Sharpe Ratio)

PSR 的 **反多重检验** 版:基准 $SR^*$ 取 "试了 $N$ 次后,纯运气下能刷出的 **期望最大 Sharpe**"。

$$SR^* = \sqrt{\text{Var}(SR)}\left[(1-\gamma)\,\Phi^{-1}\!\Big(1-\tfrac1N\Big) + \gamma\,\Phi^{-1}\!\Big(1-\tfrac1{Ne}\Big)\right]$$

$\gamma$ = 欧拉常数 ≈ 0.5772,$N$ = 试验次数,$\text{Var}(SR)$ = 各次 Sharpe 的方差。DSR $= \text{PSR}(SR^*)$。

- **直觉**:**核心防自欺指标(Bailey & López de Prado)。** 你扫 $N$ 组参数挑最优,DSR 把这份 "选最大值带来的运气" 折掉,告诉你 "在试了 $N$ 次的前提下,这个 Sharpe 还剩多少是真的"。
- **怎么读**:DSR ≥ 0.95 才放行。试得越多($N$ 越大),需要越高的 raw Sharpe 才能过关。
- **陷阱**:$N$ **必须诚实填真实试验数** —— 偷偷少报试验次数等于自欺。本框架 `deflated_sharpe_gate` 用真实 sweep size 当 $N$ 硬卡。
- **我们有**:`quant.experiment.stats.expected_max_sharpe` + `gates.deflated_sharpe_gate`。

### 最小可检测 Sharpe Minimum Detectable Sharpe

样本长度决定的 "Sharpe 要多高才能区分于 0"。

$$SR_{\min} = \frac{z_{\text{conf}}}{\sqrt{Y}},\quad Y = \text{年数}$$

- **直觉**:**样本越短,门槛越高**。2 年样本要 Sharpe ≈ 1.4(95% 置信)才显著 —— 所以短回测天然过度自信。
- **怎么读**:你的 raw Sharpe 没越过这条线 = 统计上和零无法区分,无论数字多漂亮。
- **我们有**:`audit_bars` 会报(见 [metrics.md](metrics.md))。

### 多重检验拥挤度 Crowding(advisory)

同一策略家族(family)历史上被试过多少次 —— 试得越多,"赢家" 越可能是运气。

- **怎么读**:WARN 级,提示对 Sharpe 打 haircut。
- **我们有**:`gates.crowding_warn`(程序级记账,读 ledger)。

---

## 速查表:freqtrade vs 我们

> "我们有" 列:✅ 已计算 · 🟡 易补 / 部分 · ⚠️ 未计算(交易清单已有,聚合未写)

| 指标 | freqtrade | 我们 | 一行公式 | 怎么读 |
|---|---|---|---|---|
| Total Profit % | ✅ | ✅ | $E_{\text{end}}/E_{\text{start}}-1$ | 配跨度+MaxDD 看 |
| Absolute Profit | ✅ | ✅ | $E_{\text{end}}-E_{\text{start}}$ | 跨策略不可比 |
| CAGR | ✅ | ✅ | $(E_{\text{end}}/E_{\text{start}})^{1/Y}-1$ | 比收益的正确标尺 |
| Avg Daily Profit | ✅ | ✅ | $\text{TotalProfit}/\text{天数}$ | 注意日历日 vs 交易日 |
| Market Change | ✅ | 🟡 | 各标的首末涨幅均值 | 策略需跑赢它才有 alpha |
| Total/Daily Trades | ✅ | ✅ | $\#\text{trades}/\text{天数}$ | 换手代理,配成本测 |
| Avg Stake / Volume | ✅ | ⚠️ | 平均下注 / 累计名义 | 容量与冲击成本 |
| Best/Worst Pair | ✅ | ⚠️ | 组合内收益极值标的 | 利润集中=危险 |
| Long/Short Split | ✅ | ⚠️ | 按方向拆 | 防变相 beta |
| Sharpe | ✅ | ✅ | $\bar r/\sigma_r\cdot\sqrt P$ | ≈1 好,≥2 疑过拟合 |
| Sortino | ✅ | ✅ | $\bar r/\sigma_{\text{down}}\cdot\sqrt P$ | >Sharpe=右偏(好) |
| Calmar | ✅ | ✅ | $\text{CAGR}/\lvert\text{MaxDD}\rvert$ | ≥1 可接受,≥3 优 |
| SQN | ✅ | ⚠️ | $\sqrt N\cdot\overline R/\sigma_R$ | 2–3 好,>5 疑 |
| Max Drawdown % | ✅ | ✅ | $\min_t(E_t/\max_{s\le t}E_s-1)$ | 验收硬线 ≤30% |
| Absolute Drawdown | ✅ | 🟡 | 峰值−谷底(金额) | 跨策略不可比 |
| Drawdown Duration | ✅ | ✅ | 峰→恢复前高的时长 | 熬心态,>2y 难扛 |
| Min/Max Balance | ✅ | 🟡 | $\min/\max E_t$ | 最坏时账上剩多少 |
| Win% / W-D-L | ✅ | ✅(无平局) | $\#\text{wins}/\#\text{trades}$ | 高胜率≠赚钱 |
| Profit Factor | ✅ | ✅ | $\sum\text{win}/\lvert\sum\text{loss}\rvert$ | >1.3 可用,防单笔肥尾 |
| Expectancy | ✅ | ✅ | $W\overline{\text{win}}-L\overline{\text{loss}}$ | >0 是赚钱最低门槛 |
| Expectancy Ratio | ✅ | ⚠️ | $(1+R)W-1$ | >0 即正期望 |
| Best/Worst Trade | ✅ | ✅ | 单笔收益极值 | Best 占比过高=运气 |
| Avg Duration (W/L) | ✅ | 🟡(仅合并 `avg_bars`) | 平均持仓时长 | 赢家<输家=危险 |
| Max Consec W/L | ✅ | ⚠️ | 最长连胜/连亏串 | 连亏串决定能否熬住 |
| Best/Worst Day | ✅ | ✅ | 日收益极值 | 日粒度波动体验 |
| Days W/D/L | ✅ | 🟡(仅 `win_day_pct`) | 正/零/负日计数 | — |
| PSR | ❌ | ✅ | $\Phi(\cdot)$,见上 | >0.95 显著 |
| Deflated Sharpe | ❌ | ✅ | $\text{PSR}(SR^*_{N\text{-trials}})$ | >0.95 放行,防多重检验 |
| Min Detectable Sharpe | ❌ | ✅ | $z_{\text{conf}}/\sqrt Y$ | 短样本门槛高 |
| Crowding | ❌ | ✅ | family 计数 | 试越多 haircut 越狠 |

**双向差距一目了然**:freqtrade 在 **交易质量类(⚠️)** 仍领先(SQN / 连胜连亏 / 多空拆分等我们未算)—— 因为它是逐笔回测器;我们在 **统计显著性类** 完胜 freqtrade —— PSR / DSR / 最小可检测 Sharpe / Crowding 它统统没有。我们的护城河是 **防自欺**,缺口是 **逐笔交易诊断**。

---

## 我们当前缺什么(诚实清单)

**根因**:`run_experiment` 是 **权重序列回测**,产出权益曲线 + 每期收益;逐笔清单由 `trades_from_weights` 从权重 **重建**(见文首复核更新)。因此:

- **交易清单已有、聚合仍缺(⚠️)**:Expectancy Ratio、SQN、Max Consecutive Win/Loss、Long/Short 拆分、盈利/亏损分开的 Avg Duration、W-D-L 的平局、Best/Worst Pair;Avg Stake/Volume 在权重回测里无意义。
  ~~另有 agent 正在研究给 `run_experiment` 加 trade-list 输出~~ —— 已落地:Win%、Profit Factor、Expectancy、Best/Worst Trade、平均持仓、交易笔数均在 `trade_stats`(ledger `trade_*`)。
- **易补,从权益/日收益就能算(🟡)**:Market Change、Drawdown 起止与峰谷资金、Min/Max Balance、Days Draw/Lose 分开计数。(Avg Daily Profit、Drawdown Duration、Best/Worst Day、win-day 占比已进 `compute_metrics`。)
- **已有,且是我们相对 freqtrade 的优势(✅)**:Total Return、CAGR、Sharpe、Sortino、Calmar、MaxDD(另有 `ulcer_index` / `martin_ratio`)、PSR、Deflated Sharpe、最小可检测 Sharpe、Crowding。

---

## 延伸阅读

- [指标参考(精简速查版)](metrics.md) —— 同一批指标的一句话版本
- [验证方法论](validation-methodology.md) —— 这些指标在 walk-forward / OOS / 多重检验里怎么 **组合成判决**
- [为什么回测会撒谎](../concepts/why-backtests-lie.md) —— 为什么漂亮的指标常是数据假象

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** [`backtest/report.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/backtest/report.py)
