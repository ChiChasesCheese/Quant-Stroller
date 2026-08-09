## 2026-08-09 · 市场强制不再被自定义 construct 静默关闭:construct 从"槽位"改成"组合"(qs-e1nu.2,#647)

- **修复**:`run_experiment(market="cn.stock", construct=<任意函数>)` 此前会**静默关掉** A 股
  禁做空 / 涨跌停强制 —— harness 里两处条件都写成 `market is not None and construct is None`
  (冻结分支的 `effective_signal`、walk-forward 重估分支的 `_ms_re` 三元式)。后果不是"少了一层
  保护":实际成交簿里躺着散户借不到的空头,而 `trade_mode` 闸读的是**强制前**的 intended 簿,
  所以它照样报 ok/fail,两边都不会说出「你真正成交的那个簿不合法」。ledger 行上还端端正正写着
  `market=cn.stock`。现在 `market` 非空时,市场自己的强制**永远**追加在调用者 construct 之后。
- **新增**:`quant.core.market_structure.compose_constructs(*fns)` —— construct 钩子的左到右
  组合(`None` 跳过、空参即 identity)。construct 因此不再是一个两方要抢的**槽位**,而是一条
  可以叠的链:调用者层在前、市场物理在最后。`MarketStructure.as_construct()` 同时收
  `hedge_cols=`,把"申报对冲腿豁免单名规则"这条语义从 harness 的两份内联闭包收回到市场结构层
  自己身上(默认空参与原来那一行**逐字节**相同)。
- **变更(向后兼容)**:`run_experiment` / `precompute_experiment` 的 `construct=` 类型放宽为
  `ConstructFn | Sequence[ConstructFn] | None`,可以直接传一叠钩子而不必手写嵌套(顺序因此也
  不会写反)。关键字参数,现有调用者零改动。
- **可执行形式**:`tests/probes/test_qs_e1nu_2.py`(ADR-0012)。两条主张各钉一处分支 —— 单点修
  会让另一路径继续静默漏 —— 立票时红,修好后 XPASS 摘 strict xfail,文件留作永久回归守卫;
  四个阳性对照锁住"探测器会响"和"没有过度强制"(无 `market=` 不强制、`us.stock` 仍可做空)。
  金样 `tests/integration/test_strategy_golden_e2e.py` **零改动**九条全绿(`construct=None`
  路径逐字节不变是本次修法的判据)。
- **可删的补课(不在本票范围)**:`alpha/earnings_preannouncement_tail.as_construct(market=)`
  与 `alpha/cn_lockup_supply.limit_aware_construct` 里手工重放 `ms.enforce` 的那一步现已冗余,
  两处已就地注释标记 obsolete;删除归各自维护者。`limit_aware_construct` 的 `at_limit` 那一半
  **不冗余**——那是推断规则复现不了的真实交易所涨跌停旗标。

PR link: #647
