## 2026-08-02 · Yahoo 价格源默认改为总回报口径(qs-3dwd,#629)

- **修复**:`YahooChartSource.__init__` 的 `adjusted` 默认由 `False` 翻为 `True`,
  `_SOURCE_BUILDERS["yahoo"]` 同时开始读 `data.adjusted` 配置键(此前是 `lambda c: YahooChartSource()`,
  既不默认复权**也不读那个键**)。
- **为什么**:`CONTEXT.md` 的「复权基准」条目写死了收益型研究**必须** adjusted(WMT 拆股假崩盘
  教训),`raw` 与 `eodhd` 两个 builder 都照做;Yahoo 反着来,于是 research/ 里 **28** 个构造点
  全部在测价格回报却以为在测总回报 —— 系统性**低估总回报**。而同一个 `data.adjusted: true`
  在两个 vendor 上意思相反,这本身就是个陷阱。
- **28 个调用点一行没改**。这正是把探针钉在**默认值**而不是调用点上的收益:改默认值一次修正
  全部下游,挨个改调用点会漏掉第 29 个。
- **评审报告在这条上有两处不准**,已按事实更正:构造点是 28 个不是 32,传 `adjusted=` 的是
  **0** 个不是 2(那 2 个是 `EODHDEODSource`);Yahoo **在** `_SOURCE_BUILDERS` 里,
  所以「『被排除』不是闸」的论证不成立。
- 原始 as-traded 打印仍拿得到,但要**显式**说 `adjusted=False` —— 它是审计用途,更罕见的那一侧。
