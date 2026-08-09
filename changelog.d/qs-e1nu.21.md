## 2026-08-09 · DataSource 契约六件套:spliced_cn 崩溃 / 排序 / 域外守卫 / typed empty / 去重与 volume dtype(qs-e1nu.21,#653)

- **修复(P1)**:`cn_splice.splice_bars` 遇重复 `ts` 抛 `TypeError`。它用
  `float(j.loc[anchor, "close"])` 取 rebase 锚点,而锚点日重复时 `.loc` 回的是 Series。
  `SplicedCnSource` 自称 **THE single A-share bars seam**,两个构件(`cn_stock` / `akshare_cn`)
  当时都不去重,所以 jqdata parquet 里重复的一行、或 AkShare 重发的一天,能把**每一个** CN
  消费方打崩。**取舍写在代码里**:另一半修法(把 `splice_bars` 挪进 `fetch_bars` 已有的
  `except Exception: return hist`)只要两行且更省事,被**拒绝** —— 那个 fallback 只包住
  AkShare 取数是有意的(端点不可达是 outage,退回许可档案只损失新鲜度),而重复 `ts` 是这个
  函数完全处理得了的数据**形状**;降级会静默丢掉增量,CN paper track 的 OOS 时钟就此停走而
  无人报错,并且会连 `SpliceError`(无重叠)一起吞掉。改成双侧按 `ts` 去重(后到的赢),
  与紧邻的 `splice_guidance` 一致 —— 遗漏本来就只发生在价格这条路上。
- **修复**:`npz_matrix` 从不排序,原样按 `timestamps.npy` 的**文件序**返回。它至今没出事
  靠的是 fornax 那条管线碰巧把日期轴写成单调且唯一的 —— 一个本仓不产出、也从不检查的文件的
  性质。另:`supported_markets` 原本只在 `__init__` 里设,类级 introspection 扫到空 tuple。
- **修复**:域外 symbol 静默回空(`cn_stock` / `akshare_cn` / `spliced_cn` / `npz_matrix`)。
  这四个既不查 `supports()` 也不做 symbol 映射,于是一个 US ticker 就是一个缺失的文件,与
  「这只 A 股确实没数据」不可区分,调用方把**路由 bug** 记成事实。现在抛 `ValueError`;
  `spliced_cn` 的守卫刻意放在自己这一层,否则构件的拒绝会从 AkShare 那条腿的 best-effort
  `try` 里出来、被洗成一次「增量暂时不可用」。
- **修复**:14/14 适配器的空 frame 是 object dtype —— 空结果的 `ts` **不是**非空结果那个
  `datetime64[ns, UTC]`。`df["ts"].dt` 因此在空结果上抛 `AttributeError`,而
  `pd.concat([empty, populated])` 触发 pandas 2 关于「空条目参与 dtype 决议」的 FutureWarning,
  文档明说未来版本要改行为 —— 本仓每个横截面面板都是这样按 symbol 扇入建起来的。单缝修:
  新增 `quant.data.base.empty_bars()`,14 个手写构造全部改为调它。
- **变更**:去重与 `volume` dtype **先写进契约再让适配器就范**(`quant.data.base.DataSource`
  的 docstring),而不是「多数派怎么做就叫标准」。① 一个 `ts` 一行,且**后到的那份赢**
  (重发要么完全相同、要么是修订);`ccxt`/`gecko`/`eodhd_eod`/`raw`/`openbb` 用
  `keep="first"` 的既有写法在契约里点名说清为何不可观测,免得下一个人拿「统一」去动它们。
  ② `volume` 一律 `float64`:int64 没有 NaN 的表示,于是「这根 bar 没有量的数字」唯一能写的
  是 `0.0`,而 `0.0` 已经有含义(停牌 / 无成交)—— 恰好是流动性筛、成本模型、capacity 上界
  要分的那件事。`yahoo_chart` 的去重单独说:必须加在 `.dt.normalize()` **之后**,加在
  `_parse` 的 `sort_values` 旁边删 0 行(那时两根 bar 还各自带着 14:30 / 20:00,重复是
  normalize 才制造出来的)。
- **探针**:`tests/probes/test_qs_e1nu_21.py`(ADR-0012)。25 条 strict-xfail 主张先落红版、
  单独一个 commit,再逐条修到摘标记;10 条阳性对照分别证明 `float()` 作用在 `.loc[重复标签]`
  上确实抛、npz fixture 的日期轴确实非单调、老写法的空 frame 确实让 `concat` 报警、int64 列
  存 NaN 确实要么抛要么静默升型、四个适配器对**自家**市场里没数据的代码仍须回空 frame
  (守卫不能宽到挡住自己),以及 `yahoo_chart` 的重复在 `_parse` 出口处**尚不存在** ——
  最后这条同时是指路,让那个最自然的错误修法当场露馅。
- **契约测试同步翻面**:`tests/data/test_datasource_contract.py`(qs-e1nu.4)是这条缝的可执行
  证据层,五个「反向 pin」注册表(`CRASHES_ON_DUPLICATE_TS` / `DOES_NOT_SORT` /
  `PASSES_DUPLICATE_TS_THROUGH` / `VOLUME_PASSES_VENDOR_DTYPE_THROUGH` /
  `RETURNS_EMPTY_FOR_FOREIGN_MARKET`)连同它们的反向分支全部删除,14/14 一律走规范侧。
  金样 `test_store_backend_must_not_change_the_report` 与 `test_source_swap_equivalence`
  原样绿。全量 `uv run pytest`:4954 passed / 0 failed。PR #653
