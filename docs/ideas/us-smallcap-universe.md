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

<!-- RESULTS: universe -->

## 复检清单与判决

全部过 `run_experiment(market="us.stock")` 四闸(purged-CV / DSR / trade_mode / 数据质量),成本用 **US conservative 档**(小盘点差更贵,**不放宽**),n_trials 诚实累计到 ledger。

<!-- RESULTS: verdicts -->

## 有什么坑?

- **成本墙**:小盘点差、冲击远比大盘贵。反转类高换手因子最容易死在这 —— 所以用 conservative 成本档、月频再平衡(不是日频)。
- **手数粒度**:$0.5M 摊到几百只微盘,单票手数会限制分散度(小资金特有约束,见 BACKLOG 部署线)。
- **数据脏**:退市小票的 tick 最脏(假 $30000 价、翻倍又翻回),靠 `clean_panel` 先洗。
- **capacity 只作上界**:F4 容量报告不作淘汰依据 —— propshop 教义,小容量本就是目标。

## 我们实测的结果

<!-- RESULTS: summary -->

## 延伸

- 大盘上被拒的同族因子:[BAB](betting-against-beta.md)、[残差动量](residual-momentum.md)、[52 周高点](high52w.md) —— 本页是它们的小盘续集。
- 相关概念:[为什么回测会撒谎 · 幸存者偏差](../concepts/why-backtests-lie.md)。
- A 股的对照物是 [zz1000 微盘 sleeve](../reference/strategy-families.md)(小盘月频横截面在 A 股 confirmed)。
