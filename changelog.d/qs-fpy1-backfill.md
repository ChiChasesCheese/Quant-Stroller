## 2026-08-01 · v0.8 架构评审的每一条缺陷主张现在都有可执行探针(#628)

- **新增**:`tests/probes/` 下 10 个探针,覆盖 v0.8 评审候选 A2/C/D/E/G/H 及 qs-pg3r /
  qs-sa5e / qs-q3dn / qs-g8ml。每个 = 一个 `xfail(strict=True)` 主张 + 阳性对照(ADR-0012)。
  `LEGACY_UNPROBED_BUGS` 由 11 清零;那条「白名单不许为空」的守卫**反向**改为
  「存量为零,再出现要交代」—— 强度只增不减。
- **报告的三处不准,探针按事实写**:(1) Yahoo 构造点是 **28** 个不是 32,传 `adjusted=` 的是
  **0** 个不是 2(那 2 个是 `EODHDEODSource`);(2) Yahoo **在** `_SOURCE_BUILDERS` 里,
  所以「被排除不是闸」的论证不成立 —— 真缺陷更锐利:它是唯一默认不复权**且忽略**
  `data.adjusted` 配置键的价格源,同一个 yaml 键在不同 vendor 上意思相反;
  (3) `ts_sharpe` 在 src/ 里 grep 不到,一度看似证伪了 D,实际是 f-string 拼列名,主张成立。
- **两次被机制当场抓住**:qs-3dwd 的配置键判据最初写成 `{"adjusted": False} -> False`,
  在默认已是 False 时**恒真** —— strict xfail 立刻 XPASS;qs-t435 的两条主张一度因
  `Order`/`Account` 构造错误而红,阳性对照同时挂掉,正是它们存在的意义。
  qs-pj1g 的对照也修过一次:`_realized_dispersion` 不足三行返回 `None`,两行的对照量到的是
  那个阈值而不是 book 行的可见性 —— 与 qs-ge8a 被撤回同一类错误。
- **几条探针把后果钉成了断言**,不再只是叙述:三行纯 `gate_book` 行足以定出 family 的 DSR
  离散度而 `prior_trials == 0`(qs-pj1g);生产 book 网关放行 5 倍胖手指而自称 NON-PROD demo
  的网关拒了它(qs-t435);成本档混入离散度后门槛 >4.0,**没有任何真实策略在这条线之上**
  (qs-pg3r);同一批标的、同一只退市股,只改档案是否按日历填充,survivorship 判据就翻面
  (qs-g8ml)。
- **全部离线可跑**:raw 读盘、CLI 数据缓存、ledger 都用桩或合成数据,fornax 不是前置条件。
  一条会在没有数据的机器上因**别的原因**变红的探针,和一条量错东西的探针一样坏。
