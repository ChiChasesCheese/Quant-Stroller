# FINRA 空头数据(short interest / short volume)

## 一句话

监管机构每半个月公布"每只股票有多少人在做空",每天公布"今天卖空成交了多少"——跟着知情的空头做:空头突然加仓的股票做空、减仓的做多。

## 背后的知识点(从零讲)

- **做空(short selling)**:借来股票先卖掉,跌了再买回来还,赚差价。做空的人往往是研究做得最深的专业投资者——他们要付借券费、承担无限上行风险,不做足功课不会出手。
- **Short interest(空头存量)**:某只股票当前被借出未归还的总股数——"现在有多少空头仓位压在这只票上"。FINRA(美国券商自律监管组织)要求所有券商每半个月上报一次,汇总公布。
- **Short volume(卖空流量)**:当天的成交量里有多少来自卖空指令。日度公布,但注意:**流量≠存量**——当天卖空成交多,不代表空头仓位净增加(可能当天就平了),而且其中一大半是做市商的机械性对冲卖空(中位数占比 40-50%),不是"知情空头"。
- **Days-to-cover(回补天数)**:空头存量 ÷ 日均成交量——如果所有空头同时想平仓,要买几天才买得完。这是"空头拥挤度":越高,轧空(short squeeze,空头被迫抢购回补推高股价)风险越大。
- **发布延迟(publication lag)**:半月频数据以"结算日"(每月 15 日和月末)为快照点,但 FINRA 要到**约 8 个工作日之后**才公布。用结算日对齐价格 = 用了当时市场还看不到的信息 = lookahead(前视偏差)。

## 为什么它可能有效?谁在另一边亏钱?

学术锚点是两条:Boehmer-Jones-Zhang (2008) 发现**卖空流量高的股票之后跑输**——空头是知情交易者;Rapach-Ringgenberg-Zhou (2016) 发现**空头存量是最强的市场收益预测变量之一**。经济故事:做空成本高、约束多(借券费、逼空风险、监管限制),所以愿意顶着这些成本做空的人平均掌握了负面信息,而价格因为"做空难"没有立刻消化这些信息。另一边亏钱的是**忽视空头信号的多头散户/指数资金**——他们持有正在被知情空头加仓的股票。

## 怎么把它变成一个信号?

三条预注册路径,全部只用发布日之后可见的数据(严格因果):

1. **ΔSI**:半月空头存量变化率,横截面排序,空头加仓最多的 30% 做空、减仓最多的 30% 做多,持有 10 天;
2. **Days-to-cover 拥挤度**:回补天数最高(最拥挤)的做空、最低的做多,持有 10 天;
3. **SVR 尖峰反转**:日度卖空流量占比相对自身 63 天均值的 z-score,尖峰做空、低谷做多,持有 5 天。

数据管线:`quant.data.shortdata`(FINRA 双轨归档 + PIT 对齐,发布日前可见即违规有测试钉死),契约 `us.short_interest` / `us.short_volume`。

## 有什么坑?

- **Lookahead 陷阱(最大的坑)**:半月数据 T+8 个工作日才发布。学术论文和很多博客直接按结算日对齐——回测立刻虚高。我们的 `publication_date` 派生列 + `pit_align` 把这条写死。
- **流量≠存量**:日度 short volume 含做市商卖空,水平值机械性偏高,只能用横截面相对值。
- **数据脏(实测撞上)**:首跑时基线缓存里退市壳股的次分钱报价(CPWR/SBNY)和 ticker 复用错配(MI)制造了 29 根 |日收益|>100% 的坏 bar,ΔSI 路径"看起来"有 Sharpe +0.79——**canonical 清洗后翻成 −0.40**。"多数表面 alpha 其实是数据伪影"的活教材。
- **轧空风险**:做空拥挤股票的策略天生暴露在 GME 式轧空里;清洗规则(≥2 根 |ret|>100% 整票剔除)顺带把 GME 剔了,对空头侧略偏善意——判决解读时记着。
- **License**:FINRA 数据内部研究可用,**禁止再分发**——归档目录 gitignored,绝不 commit。

## 我们实测的结果

**三条路径全部 REJECT**(2026-07-13,`research/finra_short_e2e.py`,674 只大盘股 2018→2026,ledger `finra_short_si_*` / `finra_short_svr_0`):

| 路径 | OOS Sharpe | 累计 DSR | 判决 |
|---|---|---|---|
| ΔSI 横截面 | −0.40 | P=0.05 | REJECT(清洗前 +0.79 = 数据伪影) |
| Days-to-cover 拥挤度 | **+0.89** | P=0.78 < 0.95 | REJECT(方向有正 Sharpe 但过不了去膨胀闸) |
| SVR 尖峰反转 | −0.17 | P=0.18 | REJECT |

诚实结论:在**大盘股**上空头信号基本无效——这和文献一致(短卖异象集中在小盘/难借券股票,恰好是本 propshop 的目标容量段)。Days-to-cover 是唯一有正信号的方向;若未来在小盘 universe(全 S&P 1500 或 Russell 2000 的 PIT 副本)重试,必须带上本轮已计的 trial 数。

## 延伸

- 数据契约:`config/data_contracts/us_short_interest.yaml` / `us_short_volume.yaml`(误用方式都写在 notes 里)
- 归档器:`scripts/finra_archive.py`(日度 cron 前向归档;Reg SHO CDN 只保留滚动窗,断档不可补)
- 文献:Boehmer, Jones & Zhang (2008) "Which Shorts Are Informed?";Rapach, Ringgenberg & Zhou (2016) "Short Interest and Aggregate Stock Returns"
- 相关:[四大回测陷阱](../concepts/why-backtests-lie.md)、[术语表](../reference/glossary.md)

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [想法库总览](index.md) · [catalog 总览](../catalog/index.md) |
| 下游 | [研究总账](../research-log.md) · [跑一个实验](../guides/run-an-experiment.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [playbook](../playbook.md) |
| ADR / concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [给 AI Agent](../for-agents.md) · 模板 [`_template.md`](_template.md)
- **证据:** 页内 ledger / `research/` 笔记链接;闸门见 [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
