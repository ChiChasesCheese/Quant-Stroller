# EDGAR bulk SUE-PEAD(财报后漂移,宽 universe 管线验收)

## 一句话

公司公布财报后,"超预期"的股票往往还会继续涨一到三个月(利空同理)——我们用 SEC 官方的全市场财报数据,买"惊喜"最大的、卖"失望"最大的,月度调仓。

## 背后的知识点(从零讲)

- **财报(10-Q/10-K)**:美国上市公司每季度/每年必须向证监会(SEC)提交的成绩单,里面有净利润、营收等。提交那一刻(filed date)之前,这些数字对外是保密的。
- **PEAD(Post-Earnings Announcement Drift)**:财报公布后股价不是一步到位,而是慢慢"漂"向新信息应有的位置——最经典、最顽固的市场异象之一(Ball & Brown 1968 首次发现)。
- **SUE(标准化未预期盈利)**:怎么量化"惊喜"?Foster-Olsen-Shevlin 的做法不用分析师预期:假设"这季利润 ≈ 去年同季利润"(季节性随机游走),实际值减掉这个朴素预期就是 surprise,再除以过去 8 个季度 surprise 的波动,让大公司小公司可比。
- **PIT(point-in-time)**:回测时每个数字只能在它**公开之后**才可见。财报的 PIT 锚是 filed date;后来的重述(restatement)是新版本、不能覆盖旧版本——否则你在用"未来的修正值"交易过去。
- **bulk 数据**:SEC 把全市场每季度所有 XBRL 财务数字打包成平面文件(每季一个 ~30-130MB zip)。一次下载 = 全市场覆盖,不用一家公司一次 API 调用。本仓库的增量:`quant.data.fundamentals.bulk`(65 季 × ~9 万条/季 ≈ 683 万条 fact,15,951 家公司)。

## 为什么它可能有效?谁在另一边亏钱?

另一边是**反应不足的普通投资者**:财报信息复杂、注意力有限,好消息没被一次性消化(行为金融叫 under-reaction / limited attention)。机构套利它需要横截面持仓几百只、频繁换仓,资金容量有限——所以历史上它长期存在。但也正因为它太出名,**美股大盘股上它这些年被套利得越来越干净**——这正是我们实测要回答的问题。

## 怎么把它变成一个信号?

每月第一个交易日:取每只股票**最近一次财报**(首次披露版本,filed date 之后才可见,120 天过期)的 SUE,横截面排序;做多最高的 1/5、做空最低的 1/5,等权、美元中性,持有一个月。严格因果:SUE 面板逐日只含已公开的首发数字。

## 有什么坑?

- **重述回填**:用"最新值"而不是"首发值"会把未来的修正泄漏进历史(实测 mart 里 77% 的季度期有多个版本!)。管线用 `pit.first_announced` / warehouse mart `edgar_fundamentals_pit` 的首发行。
- **fy/fp 是申报口径不是日历期**:同一 period_end 会以季/半年/九月/年多种时长重复申报,必须按 `ddate+qtrs` 选时长(取 80-100 天为季度),绝不能信 fy/fp。
- **vendor 脏数据**:真实档案里有 filed 早于 period_end 的前置日期手误(24/93k 行)和 year-2923 级别的日期 typo——解析层直接丢弃,warehouse singular 测试守回归。
- **幸存者偏差**:universe 用 S&P 500 PIT 成员史(含退市名,803 名),当日非成员当日不可交易。
- **税负轮回**:standard 四大陷阱见[回测为何说谎](../concepts/why-backtests-lie.md);本轮全部闸门(数据质量/截断不变性/DSR/成本)照过。

## 我们实测的结果

2012→2026,S&P 500 PIT universe(768 名清洗后),EDGAR bulk 首发 NetIncome SUE,月频 quintile L/S,`run_experiment(market="us.stock")` 实测成本:

| 配置 | OOS Sharpe(net) | DSR | 判决 |
|---|---|---|---|
| 持有 21d(`edgar_bulk_pead_h21`) | **+0.06** | 0.37 | **REJECT** |
| 持有 63d(`edgar_bulk_pead_h63`) | +0.06 | 0.37(累计 2 trials) | **REJECT** |

**诚实读法**:数据/PIT/截断/交易模式四闸全 OK——被拒的不是管线,是 alpha 本身:**美股大盘股上经典 SUE-PEAD 在 2012 年后已被套利到统计不可分于零**(与本仓库 alpha 地图"美股静态因子死"主线、及学界 post-2000s PEAD 衰减文献一致)。这是一次**管线验收**:bulk 摄取→契约→PIT 面板→四闸的整条链用一个已知难题跑通了。宽 universe 里 PEAD 的残值(小盘/微盘、盈利公告择时、与分析师预期结合)是另外的 family,须另立预算。收据:`research/edgar_bulk_pead.py`,ledger `edgar_bulk_pead_h21/h63`,契约 `config/data_contracts/us_edgar_fundamentals.yaml`,warehouse `stg_edgar_fundamentals`/`edgar_fundamentals_pit`。

> **2026-07-14 后续**:小盘/微盘那条残值已经复检——[小盘正交证据](smallcap-orthogonal-evidence.md)把同样的首发 NetIncome SUE 搬到 survivorship-free 小盘,OOS Sharpe 从大盘的 +0.06 抬到 **+0.55**、且**真·市场中性**(与等权小盘相关 −0.25),DSR 0.848 差一口气没过闸。这是美股侧第一个"正且正交于价量簇"的 lead——大盘死、小盘活,验证了 Bernard-Thomas (1989) 的小盘 PEAD 更强。

## 延伸

- Ball & Brown (1968) — 财报后漂移的发现之作;Foster, Olsen & Shevlin (1984) — 本文用的 SUE 定义
- 数据面:[数据治理](../deep/data-governance.md)、[数据管线](../deep/data-pipeline.md)(raw→bars→panel 与本 family 的 raw zip→records→PIT mart 同构)
- 相关思路:`sue_pead`(早期三行业小样本 family)、PR #187 的可部署市场中性 PEAD 线(不同 family;2026-07-19 **未合并即关闭** —— 探针直读 raw、破 layer-discipline 闸,且结论与 main 矛盾,见 `docs/milestones/2026-07-18-alpha-fleet.md`)
- [术语表](../reference/glossary.md)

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
