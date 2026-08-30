## 2026-08-30 · audit_bars 增 series 语义声明:负利率不再被当成坏数据(qs-e1nu.24,#712)

- **新增**:`quant.data.quality.SeriesSemantics`(`"price"` | `"level"`),`audit_bars(...,
  semantics=)` 与 `cross_market_close_panel(..., semantics=)`。**默认 `"price"` 逐位不变**
  (金样 `test_price_semantics_unchanged` 钉住:默认与显式 price 的每个 check 的
  name/severity/message/detail 全等,判据集合一条不少)。
- **修复**:`cross_market_close_panel` 对每条**保留**的序列调 `raise_if_failed()`,而
  `_check_ohlc` 的 `OHLC<=0` 判据在收益率 level 上把整段负利率时代误判成缺陷(committed 档案实测:
  DE1Y **2092** 个负值日 / FR3M 2127 / ES3M 1913 / DE10Y 788;US3M 10 天是 2008/2020 票据挤兑,
  那反而是真实市场)。于是该 helper 对收益率面板**根本不可用**,
  `research/bond_term_carry_prep.py` 与 `research/cn_fut_carry_round2.py` 只能把它的语义 inline 复刻。
- **扩面(票面低估了)**:隐含价格语义的不止一条,一次把**五条**都设计进接口,而不是做一个
  只修一条判据的半截缝 —— ①`ohlc_sanity` 的正值断言;②`constant_series`(央行钉住利率时
  close 真的不动)FAIL→WARN;③`staleness` 的 `zero_volume_bars`(收益率面板没有有意义的
  volume)只在 price 下计;④`outliers` 的 `log(x_t/x_{t-1})` 在序列穿过零后**没有定义**
  (有阳性对照实测出 NaN),level 改量绝对步长;⑤`quote_bounce` / `ohlc_basis_consistency`
  在 level 下**不出现** —— 前者从 `close.pct_change()` 的一阶自相关推断买卖价跳动,后者问
  open/close 的**复权**基准,收益率两样都没有。**跳过好过自信地回答一个错的问题。**
- **方向是「哪些问题问得出口」,不是「把闸放松」**(#648 先例:报告不消音,raise 只武装价格侧)。
  level 下 `raise_if_failed` 一样致命;平段仍然 WARN 出来。
- **换掉正值断言的是一条自定标的错刺判据**,不是一个绝对阈值 —— 这一点是实测逼出来的:
  一个「5.0 绝对跳变(500bp,远超任何真实日内变动)」的阈值**漏掉了** 4.9% 序列里的 `0.000`
  假打印,因为 4.9 < 5.0。任何大到能忽略 0.05% 序列的常数,都大到会漏掉 4.9% 序列的错刺。
  现判据用序列**自己的** `median(|Δx|)` 作尺度,并要求「出去又回来」
  (`_LEVEL_SPIKE_REVERSION`),于是一次**单向**的政策台阶不会被判成缺陷(有阳性对照钉住)。
  完全钉住的利率 scale=0 ⇒ 任何一次移动都异常,这正是「钉住的曲线上有一个坏打印」那种情况。
- **未做(刻意)**:票面点名的 `"return"` 语义**没有实现**。它今天没有调用方,而且不是
  「level 换个名字」——`_check_quote_bounce` 的整条推断(`close.pct_change()` 的一阶自相关)
  在列里已经是收益时说的是**另一件事**。没有真实调用方就去猜,产出的正是本 epic 要消灭的半截缝。
