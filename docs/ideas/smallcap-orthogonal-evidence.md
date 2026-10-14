# 小盘上的正交证据(盈余惊喜 SUE-PEAD / 内部人净买入)

> 2026-07-14:美股侧第一次把两条**价格之外**的证据源放到 survivorship-free 小盘上复检。结论一句话:**盈余惊喜(SUE-PEAD)在小盘上被显著救活**(大盘 +0.06 死 → 小盘 +0.55,且真正市场中性、相关 −0.25),差一口气没过闸(DSR 0.85<0.95);**内部人净买入没救活**——唯一正的那本(长仓 0.44)和小盘大盘相关 0.98,是 beta 打包不是 alpha,中性化后转负。

## 为什么做这件事

[美股小盘 universe](us-smallcap-universe.md) 把大盘上死掉的价量因子搬到小盘,救活了低风险簇(52 周高点 / 低波 / 动量),但 [小盘低风险簇 combo](smallcap-lowrisk-combo.md) 发现这些 sleeve **相关 ρ≈0.9,是同一根轴**,拼在一起买不到独立广度——那一轮的诊断是:**瓶颈不是成本墙,是缺正交于价格的新证据**。这一页就是去找那个正交证据:财报数字(盈余惊喜)和内部人真金白银的买卖,都不是从价格算出来的,理论上能给低风险簇补上第二根轴。而且文献早就说这两条的 alpha 都集中在**小、少人跟踪**的公司(Foster-Olsen-Shevlin 1984;Lakonishok-Lee 2001;Cohen-Malloy-Pomorski 2012),小盘正是它们的老家。

## 背后的知识点(从零讲)

- **正交证据是什么意思?** 两个信号如果都从收盘价算出来(动量、反转、波动率),它们再多也可能是同一件事的不同说法(见 combo 页 ρ≈0.9)。而"这家公司这季度赚了多少钱""哪个高管上周掏钱买了自家股票"——这些数字**不在价格里**,是独立的新信息。把它们加进来,才可能给一本组合真正的第二根支柱。
- **SUE(标准化未预期盈利)**:量化"财报惊喜"。不用分析师预期,Foster-Olsen-Shevlin 假设"这季利润 ≈ 去年同季利润",实际减去这个朴素预期就是 surprise,再除以过去 8 季 surprise 的波动做标准化。买"惊喜"最大的、卖"最失望"的,月频。详见 [EDGAR bulk SUE-PEAD](edgar-bulk-pead.md)。
- **内部人净买人数比率**:高管/董事买卖自家股票要 2 个工作日内报 SEC(Form 4)。数**人头**不数股数(行权拿股无信息,三个人各自掏钱买才有料):过去 6 个月净买入人数减净卖出人数,除以总人数。详见 [内部人交易(Form 4)](insider-form4.md)。
- **PIT 死亡线(这两条的生死)**:回测里一个数字只能在**它公开之后**才可见。财报锚 filed_date,Form 4 锚 filing_date(EDGAR 受理日),必须**严格早于**信号日——按交易发生日(transaction_date)对齐就是偷看未来(交易比申报早 0-2 天)。本轮 SUE 面板逐日只含已首发的数字、120 天过期;内部人比率只数 filing_date 严格 < t 的申报。
- **beta 打包(为什么"正的夏普"可能是假的)**:一本只做多的小盘组合,天然跟着小盘大盘一起涨。如果它的收益和"等权买全部小盘"相关 0.98,那它赚的是 beta(市场风险溢价),不是选股 alpha——换成美元中性的多空(long 好的、short 差的)就现原形。

## 我们怎么测的

同一个小盘 universe(`quant.data.smallcap.smallcap_ohlcv_panels`:动态因果 ADV、PIT、含退市名、剔除 S&P 500 成员),两条线各自把价格外的 PIT 面板对齐到"成员 × 日期"网格(CIK↔ticker 映射、filing/filed 严格因果),月频横截面,过 `run_experiment(market="us.stock")` 四闸,**US conservative 成本(小盘点差更宽,绝不放宽)**,capacity 只作上界。n_trials 按 family 在 ledger 里累计(诚实计多重检验)。数据在 fornax 归档:SEC EDGAR bulk 财报 65 季(2010q1→2026q1,5.2 GB)、Form 4 内部人 81 季(2006→2026,727 万行 /21,776 tickers)。

## 覆盖率(小盘上到底有多少数据)

| 证据源 | 有数据的小盘名 | 事件/行数 | 说明 |
|---|---|---|---|
| EDGAR SUE | 2,221 / 10,574(**21%**) | 79,544 个 SUE 事件、2,345 tickers、238 万 date×name 单元 | 每日中位 624 只有活 SUE、最多 1,003 只 |
| Form 4 内部人 | 6,601 / 11,263(**59%**) | 面板内 391 万行;P/S 191 万 → 167 万(CMP 剔 routine −12.8%) | 959 万个非零信号单元 |

覆盖不是瓶颈——小盘 filer 一样勤报 SEC(退市名也报到退市那天)。SUE 覆盖低一些是因为要凑齐"连续几季首发净利润 + 去年同季"才算得出一个 SUE。

## 实测结果

2010→2026 小盘 universe(10,574–11,263 名),月频横截面,US conservative 成本,四闸:

| family / 配置 | OOS Sharpe(net) | 与等权小盘相关 | DSR | 判决 | 读法 |
|---|---|---|---|---|---|
| **`smallcap_sue_pead`** h21(SUE 五分位 L/S) | **+0.55** | **−0.25** | 0.848 | REJECT | 大盘 +0.06 死 → 小盘 +0.55,**真·市场中性**,离活边差一口气 |
| `smallcap_sue_pead` h63(持有更久) | +0.55 | −0.25 | 0.848 | REJECT | 月频调仓主导,持有期几乎不改结果 |
| `smallcap_sue_pead` mom 复合(SUE×12-1 动量) | +0.31 | −0.36 | 0.514 | REJECT | 加动量反而**变差**(与 CN PEAD"复合才有值"相反:纯 SUE 更强) |
| **`smallcap_insider_netbuy`** lo_cmp(长仓,剔 routine) | +0.44 | **+0.98** | 0.801 | REJECT | 正的夏普 100% 是 **beta 打包**——长仓小盘=买小盘大盘 |
| `smallcap_insider_netbuy` ls_cmp(中性 L/S,剔 routine) | **−0.20** | −0.08 | 0.124 | REJECT | 去掉 beta 就现原形:中性化后**负 alpha** |
| `smallcap_insider_netbuy` ls_raw(中性 L/S,不剔 routine) | −0.26 | −0.10 | 0.046 | REJECT | CMP routine 过滤帮了一点点,但仍是负 |

## 诚实读法

- **SUE-PEAD = 美股侧第一个"活着的"价格外 lead(borderline)**。小盘把大盘上统计不可分于零的经典 PEAD(+0.06)抬到 **+0.55**,而且它是这一轮唯一**既显著为正又真正正交**的信号(与等权小盘相关 **−0.25**,不是 beta 打包)。它在整个小盘栈里 DSR 0.848,和 52 周高点(0.887)、动量(0.854)、低波(0.832)同属最高一档——但都卡在 0.95 门槛下差一口气。SUE 的关键价值不在它单独过没过闸,而在它**和低风险价量簇正交**(相关 −0.25),正好是 [combo 页](smallcap-lowrisk-combo.md)喊缺的第二根轴——它是下一步"低风险簇 + SUE"双轴组合最该先试的料。(更新:同日已试,见[小盘双轴 combo](smallcap-xaxis-combo.md)。两轴相关 −0.05,但组合仍 REJECT:净 Sharpe 0.67 / 0.76,累计 DSR 0.41 / 0.52。)
- **内部人净买入 = 干净的 REJECT,beta 陷阱在每个市值档都成立**。文献指小盘,但四闸下唯一正的那本(长仓 0.44)和小盘大盘相关 **0.98**,比 mega-cap 那轮的 0.76 更彻底是 beta;换成美元中性的多空,alpha 直接转负(−0.20)。CMP routine 过滤把 −0.26 救到 −0.20(方向对、量太小)。结论:**我们 PIT+成本诚实的四闸下,小盘内部人净买人数比率没有可用的正交 alpha**——不是覆盖不够(59% 的名有数据),是信号本身在这个口径下不成立。
- 两条都 REJECT,但意义完全不同:SUE 是"差一口气、且正交、值得进下一轮组合"的活线索;内部人是"方向证伪、beta 打包"的封存线索。**这正是四闸该干的活**——把"看着能用的表头"和"真能用的 alpha"分开。

## 延伸

- 大盘对照:[EDGAR bulk SUE-PEAD](edgar-bulk-pead.md)(+0.06 死)、[内部人交易(Form 4)](insider-form4.md)(mega-cap beta 打包)
- 同 universe:[美股小盘 universe](us-smallcap-universe.md)、[小盘低风险簇 combo](smallcap-lowrisk-combo.md)(本页是它喊缺的"正交证据")
- 概念:[多重检验为什么危险](../concepts/multiple-testing.md)(DSR / 累计 n_trials)、[回测为何说谎](../concepts/why-backtests-lie.md)(beta 打包 = 幸存的四大陷阱之一)
- 文献:Foster-Olsen-Shevlin (1984) SUE 定义;Bernard-Thomas (1989) 小盘 PEAD 更强;Lakonishok-Lee (2001)、Cohen-Malloy-Pomorski (2012) 内部人数人头 + routine 过滤
- 收据:`research/smallcap_sue_pead_e2e.py`、`research/smallcap_insider_e2e.py`;可复用信号构件 `research/pods/_shared/fundamental_events.py`(seasonal SUE + PIT 面板;2026-08 qs-6yyk.12 从 `quant.alpha` 迁出,REJECT 后无 src 消费者);ledger `smallcap_sue_pead_*` / `smallcap_insider_netbuy_*`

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
