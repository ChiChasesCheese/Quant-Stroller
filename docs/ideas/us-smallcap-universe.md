# 美股小盘 universe(把"大盘上死掉的因子"搬到小盘复检)

第一次把整条美股 alpha 栈搬到 **S&P 500 之外的小盘/微盘**上跑。这是什么、怎么造这个 universe、以及一批因子在小盘上的诚实判决。

## 一句话

**很多经典因子(短期反转、低波/BAB、非流动性溢价、size)在大盘 S&P 500 上是死的 —— 因为它们本来就该在"小盘"才活。** 于是我们造了一个干净的小盘 universe,把这些因子逐个搬过去复检。

## 为什么要专门造一个小盘 universe?

本仓库原来的美股横截面研究都跑在 **S&P 500**(大盘)上(见 [BAB](betting-against-beta.md)、[残差动量](residual-momentum.md)、[52 周高点](high52w.md) —— 全在大盘上被诚实拒绝)。但金融学里这几个效应的教科书栖息地是 **小盘**:

- **短期反转**:小票流动性差、做市商库存压力大,超卖后反弹更猛 —— 最经典的"小容量才有"效应。
- **低波 / BAB**:大盘 −0.06 / −0.14;小盘散户"彩票偏好"更强(爱买浪的小票),低波折价可能翻正。
- **非流动性溢价(Amihud)**:定义上就是"越难交易越有溢价",小盘是它的原生栖息地。
- **size 本身**:小盘内部再切,最小档理论上有超额。

对一个 **< $0.5M 的自营 propshop**(见 [资金规模约束](../concepts/why-backtests-lie.md)),小容量 alpha 不是缺点、是**武器** —— 大机构进不来的地方正是我们的地盘。所以"小盘能不能活"这个问题,对我们比对任何大基金都值钱。

## 难点:没有市值字段,怎么定义"小盘"?

我们的数据源(EODHD $29.99 档)清单里**没有市值、没有行业**。所以"小盘"不能用市值线切。解决办法:**用因果 ADV(平均成交额)动态定义**,逐日、point-in-time、零 look-ahead:

1. **枚举**交易所挂牌的普通股(NASDAQ/NYSE/ARCA/BATS/AMEX,含**退市**股),按清单的 `Exchange` 字段**剔除深度 OTC 垃圾**(PINK/NMFQS/OTCGREY/OTCQB…)。
2. **排除**当期 S&P 500 成员(它们按定义是大盘)—— 用和大盘 universe 同一套 [PIT 成分历史](../reference/glossary.md)。
3. **加可交易下限**:滞后 63 日 ADV ≥ $500k、价格 ≥ $2($0.5M 的钱进得去的最小流动性,又不至于是仙股)。
4. **取最不流动的一档**(按滞后 ADV 排名的底部 50%)—— 真正的小票,免得一个大 ADR 或刚跌出指数的中盘混进来充数。

**关键:所有流动性/价格判据都滞后一天(`shift(1)`)** —— 一只票**当天自己的**成交量永远不能让它当天"变成小盘成员"。这样 universe 定义本身零 look-ahead。退市股在存活期内正常持有、然后序列终止(**survivorship-free**:`audit_universe` 的 survivorship 检查必须 PASS,即篮子里确有提前终止的死票)。

代码:`quant.data.smallcap`(`smallcap_ohlcv_panels` / `smallcap_membership` / `us_listed_common_stock`),是大盘 `quant.data.panel.us_ohlcv_panels` 的小盘孪生。

## universe 规模

在 fornax EODHD raw 上实测(2005-02 → 2026-06,`research/smallcap_us_recheck_e2e.py`):

- 枚举挂牌普通股(NASDAQ/NYSE/ARCA/BATS/AMEX,含退市):**22,821 只**(其中约 19,185 只有价格序列)。
- 经"排除 S&P 500 成员 + ADV 底 $500k + 价 ≥ $2 + 最不流动 50% 档",最终 universe:**11,787 只曾入选**,跨 5,385 个交易日。
- **逐日成员数:中位 1,721**(min 1,202 / max 2,498 / mean 1,710)—— 一个宽厚的横截面,远大于 S&P 500 的 ~500。
- **survivorship 检查 PASS**:400 名抽样里 **287 条序列提前终止**(退市死票确实在场)——不是幸存者名单。

## 复检清单与判决

全部过 `run_experiment(market="us.stock")` 四闸(purged-CV / DSR / trade_mode / 数据质量),成本用 **US conservative 档**(小盘点差更贵,**不放宽**),月频再平衡,n_trials 诚实累计到 ledger。

| family | 方向 | OOS Sharpe | 累计 DSR | 判决 | 卡在 |
|---|---|---|---|---|---|
| `smallcap_high52w` | 多 52 周高点近似(0.2 分位) | **+0.66** | 0.887 | REJECT | 累计 DSR<0.95 |
| `smallcap_momentum_12_1` | 12-1 动量 L/S | **+0.59** | 0.854 | REJECT | 累计 DSR<0.95 |
| `smallcap_lowvol_long` | 低波多头(0.2 分位) | **+0.58** | 0.832 | REJECT | 累计 DSR<0.95 |
| `smallcap_size` | 内部再切、多最小 ADV | +0.41 | 0.675 | REJECT | 累计 DSR<0.95 |
| `smallcap_bab` | 低波多 / 高波空 | +0.32 | 0.582 | REJECT | 累计 DSR<0.95 |
| `smallcap_illiquidity` | 多高 Amihud 非流动 | **−0.30** | 0.032 | REJECT | 负号(成本墙) |
| `smallcap_reversal_1w` | 1 周反转 L/S | **−0.37** | 0.011 | REJECT | 负号(成本墙) |
| `smallcap_reversal_1m` | 1 月反转 L/S | **−0.73** | 0.000 | REJECT | 负号(成本墙) |

判决数字以 ledger 为准(canonical 在 `$QUANT_LEDGER`,ADR-0009;仓库镜像 `research/ledger_snapshot.parquet` 的 `smallcap_*` 行;`uv run quant scoreboard` 可查)。

**最关键的一句:没有任何因子从大盘的 REJECT 翻成小盘的 PASS。** 但符号讲了个清楚的故事(见下)。

## 有什么坑?

- **成本墙**:小盘点差、冲击远比大盘贵。反转类高换手因子最容易死在这 —— 所以用 conservative 成本档、月频再平衡(不是日频)。
- **手数粒度**:$0.5M 摊到几百只微盘,单票手数会限制分散度(小资金特有约束)。
- **数据脏**:退市小票的 tick 最脏(假 $30000 价、翻倍又翻回),靠 `clean_panel` 先洗。
- **capacity 只作上界**:F4 容量报告不作淘汰依据 —— propshop 教义,小容量本就是目标。

## 我们实测的结果

**结论:8 个因子全 REJECT —— 但小盘把"低风险/锚定"这一族的符号救活了。**

分两簇看,故事很干净:

1. **低风险 / 锚定簇在小盘上是正的**:52 周高点 **+0.66**、动量 **+0.59**、低波 **+0.58**、size **+0.41**、BAB **+0.32**。对照大盘:[BAB](betting-against-beta.md) 在干净 S&P 500 上是 **−0.06 / −0.14**(危机里也证伪),[52 周高点](high52w.md)、[残差动量](residual-momentum.md)是"动量/beta 换皮"被拒。**同样的因子,换到小盘,符号从死/负翻成正** —— 证实这些效应的栖息地确实是小盘(散户彩票偏好、关注度低、套利资金进不来)。只是**净 conservative 成本后,累计 DSR 最高才 0.887(<0.95)**,离认证还差一口气 —— 正的、真实、但不够强到过闸。

2. **成本敏感 / 高换手簇是负的**:1 周反转 **−0.37**、1 月反转 **−0.73**、非流动性多头 **−0.30**(且 −77% 回撤)。反转是最高换手的因子,conservative 小盘点差直接把毛 alpha 吃穿;非流动性多头按定义去持"最难交易"的票,成本墙 + 抱着易爆的仙股垃圾 → 负。**这正是 [alpha 研究地图](../concepts/why-backtests-lie.md)反复讲的"真约束是执行成本"在小盘的放大版。**

**对 propshop 的含义**:低风险簇(尤其 52w-high / 低波)在小盘上是正 Sharpe 的诚实"接近未过闸",是**下一步值得细做的方向**(降换手、专属小盘成本档、或和 A 股 zz1000 微盘 sleeve 拼低相关 book);反转/非流动性这条,小盘也救不活,封存。capacity(F4)按教义只作上界不作淘汰 —— 但 $0.5M 摊到中位 1,721 只候选上,容量从来不是这里的约束。

**为什么这次可信**:survivorship 检查 PASS(287/400 抽样退市序列在场),不是幸存者名单撑起来的假 alpha;成本用的是从不放宽的 conservative 档;n_trials 累计进 ledger。所以这是一批**诚实的 REJECT**,而"小盘救活低风险簇符号"是这一铲真正的信息增量。

### 没做的:基本面小盘复检(下一波)

- **ROE quality** 已有一次小盘一次性实验(`research/fundamentals_smallcap.py`,99 名 EDGAR 抽样):Sharpe **−0.51**,高 ROE 小盘反而跑输,暗示是**价值**(便宜/困境股跑赢)而非质量在小盘起作用。
- **SUE-PEAD / 内部人净买入** 在本 survivorship-free 全集上的复检**标为下一波**:EDGAR/Form4 的 raw 在 fornax 尚未按本 universe 对齐归档,本轮不卡在数据接入上。
  (2026-07 更新:已做完,两 family 全 REJECT —— SUE-PEAD 小盘 +0.55 / DSR 0.848,内部人净买入是 beta 打包;见[小盘正交证据](smallcap-orthogonal-evidence.md)与[小盘双轴 combo](smallcap-xaxis-combo.md)。)

## 延伸

- 大盘上被拒的同族因子:[BAB](betting-against-beta.md)、[残差动量](residual-momentum.md)、[52 周高点](high52w.md) —— 本页是它们的小盘续集。
- 相关概念:[为什么回测会撒谎 · 幸存者偏差](../concepts/why-backtests-lie.md)。
- A 股的对照物是 [zz1000 微盘 sleeve](../reference/strategy-families.md)(小盘月频横截面在 A 股 confirmed)。(2026-10 注:该 sleeve 已被[研究总账](../research-log.md)下修为 regime 依赖的 size 赌注,研究闸重跑 OOS 0.27 REJECT,见 [zz1000 期指对冲](zz1000-index-futures-hedge.md),不再是 confirmed。)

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
