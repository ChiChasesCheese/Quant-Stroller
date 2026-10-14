# 内部人交易(SEC Form 4 净买人数)

> 2026-07-13 首轮实测:90 只美股 mega cap 上,3 条预注册路径**全部 REJECT**。长仓版 0.69 的夏普与等权大盘相关 0.76 —— 是 beta 打包,不是 insider alpha。
>
> 2026-07-14 [小盘复检已完成](smallcap-orthogonal-evidence.md)(survivorship-free 小盘,59% 名有 Form 4 数据):**同样证伪**。唯一正的长仓 0.44 与等权小盘相关 **0.98**,比 mega-cap 更彻底是 beta;换成美元中性 L/S,alpha 转负(−0.20)。文献指小盘,但我们 PIT+成本诚实的四闸下,内部人净买人数比率在每个市值档都不成立——方向封存。

## 一句话

公司高管和董事买卖自家股票要**公开申报**(SEC Form 4);跟着"最知情的人"走 —— 很多内部人**买**的股票做多、很多内部人**卖**的做空。

## 背后的知识点(从零讲)

**什么是内部人(insider)?** 美国证券法把公司的高管、董事、持股 10% 以上的大股东称为 insider。他们比任何分析师都了解自家公司 —— 订单、成本、诉讼、还没发布的产品。

**什么是 Form 4?** 内部人只要买卖了自家股票,必须在 **2 个工作日内**向 SEC 提交一张 Form 4 表格,写明谁、哪天、买还是卖、多少股、什么价。这些表格全部公开,SEC 还打包成季度数据集(2006 年至今,每季约 10 万条交易行)。

**为什么"数人头"而不是"数股数"?** 一个 CEO 行权拿到 50 万股的"买入"没有任何信息(那是薪酬);三个不同的高管同一个月各自掏真金白银买 1000 股,信息量反而大。所以经典文献(Lakonishok-Lee 2001)数的是**人数**:过去 6 个月里,净买入的内部人数减净卖出的人数,除以总人数 —— 这叫**净买人数比率**。另一个原因很实际:申报的股数不复权,跨年加总会被拆股污染。

**什么是 routine 交易者?** 很多高管每年 1 月固定卖股(交税、分散化、10b5-1 计划)—— 像闹钟一样准时的交易不含信息。Cohen-Malloy-Pomorski (2012) 的过滤:同一个人连续 3 年在同一个月交易 = routine,从信号里剔掉,剩下的"机会主义"交易才可能有料。

## 为什么它可能有效?谁在另一边亏钱?

- **信息不对称是真实存在的**:内部人合法地比市场早知道基本面的方向(交易未公开重大信息违法,但"对公司前景的整体感觉"合法)。学术档案里,机会主义内部人买入后的超额收益是被反复复现的结果之一。
- **谁在另一边**:对 Form 4 视而不见的普通投资者 —— 信号是公开的,但读 SEC 表格又慢又枯燥,散户和很多机构都懒得看。
- **为什么可能已经死了(在大盘股上)**:正因为公开,这是**最容易被套利的另类数据**之一 —— 大量数据商直接卖清洗好的 insider 信号,mega cap 上早被机构盯干。文献里的 alpha 一直集中在**分析师覆盖少的小盘股**。

## 怎么把它变成一个信号?

```
每个月底 t,对每只股票:
  取过去 6 个月里、且在 t 之前已经公开申报的 P(公开市场买入)/S(卖出)交易
  每个内部人按净股数定方向:净买 = 买家,净卖 = 卖家
  ratio = (买家人数 − 卖家人数) / 交易过的总人数
做多 ratio > 0 的、做空 ratio < 0 的(等权、美元中性),持有一个月。
```

**PIT 生死线(这个数据集特有)**:信号时刻必须用 **filing_date(SEC 受理日)**,不是 transaction_date(交易日)—— 两者差 0–2 天(迟报的差几周)。用交易日对齐价格 = 用还没公开的信息 = lookahead。我们实测还发现:SEC 季度数据集里**没有受理的钟点**(只有日期),所以规则收紧为"受理日 d 的申报,严格 d 之后才可见";另外真实数据里有 19 行"受理日早于交易日"的日期倒挂故障行,入库前剔除。代码:`quant.data.insider`(source/store/pit 三层),归档器 `scripts/form4_archive.py`,契约 `config/data_contracts/us_insider_form4.yaml`。

## 有什么坑?

- **lookahead 陷阱**(上面的 PIT 生死线)—— 这是[四大回测陷阱](../concepts/why-backtests-lie.md)里"用了未来数据"的教科书案例,而且格外隐蔽:transaction_date 看起来就是"事件发生的日子",用它天经地义 —— 错。
- **修正表**:Form 4/A 是对原申报的更正,必须覆盖原事件,否则同一笔交易算两次。
- **代码过滤**:只有 P(公开市场买)和 S(卖)是"掏自己钱包"的 conviction 交易;行权(M)、授予(A)、扣税(F)、赠与(G)都要剔掉,不然薪酬流会淹没信号。
- **股数不复权**:见上面"数人头"—— 绝不能跨期加总原始股数。
- **universe 偏差**:在大盘股上测出"没效"不等于方向死了 —— 文献 alpha 在小盘;反过来,只拿小盘复现文献数字也要先过 survivorship-free 这一关。

## 我们实测的结果

**结论:首轮 3 条预注册路径全部 REJECT(90 只 mega cap,2006–2026)。**

数据:SEC 季度数据集 81 季(2006q1→2026q1)、296,385 行归一化交易、74 只有内部人记录;成本用 us.stock central 实测档;累计 DSR 按 family 记账(`research/insider_form4_e2e.py`,ledger 行 `insider_form4_*`,仓库镜像 `research/ledger_snapshot.parquet`):

| 路径 | OOS Sharpe | 判决 | 卡在哪 |
|---|---|---|---|
| L/S + CMP routine 过滤(主注册) | −0.09 | REJECT | DSR 0.04 |
| 长仓-only + CMP 过滤 | **0.69** | REJECT | DSR 0.80 < 0.95 |
| L/S 不过滤(诊断) | −0.06 | REJECT | DSR 0.04 |

两个诚实的细节:

- **长仓版的 0.69 是假象**:它与等权大盘的相关是 **0.76** —— "买有内部人净买入的 mega cap"约等于"买大盘",赚的是 beta;累计 DSR 按 3 次尝试的夏普离散度把它压回 REJECT,正是这道闸存在的意义。
- **routine 过滤剔掉了 27.5% 的 P/S 行,但信号面板相关仍 0.92** —— 在 mega cap 上过滤与否都没有横截面 edge,说明问题不在噪音清洗,而在这个 universe 里根本没剩下可赚的信息差。

**下一步(不算新 trial,是换 universe)**:等 survivorship-free S&P 500 全集(~1200 名,PR #204)落地后在中小盘复检 —— 那才是文献说 alpha 所在的地方,也与本项目"小资金优先小容量 alpha"的约束一致。(2026-07-14 更新:复检最终改在 survivorship-free 小盘 universe 上做,同样 REJECT——见页首与[小盘正交证据](smallcap-orthogonal-evidence.md)。)

## 延伸

- [为什么回测会撒谎](../concepts/why-backtests-lie.md)(lookahead 与多重检验两个陷阱在本页都真实出场)
- [多资产组合 book](multi-asset-book.md)(单因子弱 ≠ 无用 —— 若小盘复检出弱正 edge,归宿是进组合)
- 文献锚:Lakonishok & Lee (2001) *Are Insider Trades Informative?*;Cohen, Malloy & Pomorski (2012) *Decoding Inside Information*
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
