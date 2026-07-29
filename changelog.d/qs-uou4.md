## 2026-07-28 · cadence 不变性 CI 测试矩阵:book x 节奏对 x hermetic 样本(qs-uou4,#588)

- **新增**:`tests/experiment/test_cadence_invariance.py` —— 落地 cadence 不变性契约设计
  (`docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md` §4)的完整测试矩阵,
  T7(收尾票):真实 `BOOK_REGISTRY` 的 `us_diversified`/`overnight_etf` 各跑一遍「日频面板
  replay」vs「1m 聚合到日频面板 replay」,`replay_decisions`/`diff_sequences`(qs-x8s7,复用不
  重写)逐位比对决策序列(`weight_atol=0.0`);外加一本**最小、测试局部**的 crypto.spot book
  (不注册进 `BOOK_REGISTRY`,注册是产品决策不是测试需要)。合成 1m/daily fixture(自造,不联网、
  不读 `.baseline_cache`)按 `panel_view` 自身的 as-of 规则构造 —— 每天两根 fine bar(离指定
  moment 前 3 分钟的"毒丸"诱饵行 + 恰好落在 moment 瞬时的真值行),证明比对不是靠"只有一行所以
  随便选都对"的空转,而是真的在验证 as-of 选行逻辑。`_KNOWN_CADENCE_EXEMPTIONS: dict[tuple[str,
  str], str]` 沿用 `tests/papertrack/test_dryrun_book_suite.py` 的 `_KNOWN_FINDINGS` 格式,通过
  `pytest.param(..., marks=pytest.mark.xfail(strict=True))` 在收集期静态挂载(不是运行期
  imperative `pytest.xfail()`)—— 真正的 strict 语义:一旦某行意外转绿,CI 直接报红,不是悄悄
  passing。**该表目前为空**:两本股票 book 都只在 session 边界(open/close)决策,从不落在盘中,
  §2.3 的除权日模糊性只发生在盘中 moment(如 15 分钟一档的 PeriodicMoment);另用
  `ex_date_free_window`(qs-spuj,#587)显式核实合成 fixture 的窗口不含任何已知 ex-date —— 两条
  独立证据,不是"恰好没撞见"。crypto 行结构上不可能出现在该表(无拆股分红概念),用一条独立断言
  测试直接钉死这条契约("零豁免全绿"是本契约唯一无条件绿的一行)。crypto book 的决策 moment 用
  固定 UTC 23:59 的日频锚点(不走 `moments_of`/`market_config`——`crypto.spot` 无 regular
  session,`moments_from_anchors` 会抛"declares no regular session")。us_diversified 用 290
  天合成窗口(覆盖两个真实的月度 `schedule.fires` 事件,越过 12-1 动量的 240 天预热门槛,避免序列
  全是 `weights=None` 的空转比对——单独一条测试钉住这一点)。附带随手核实:构造一个恶意破坏的 fine
  bars 副本手动跑 `_cadence_diff`,确认比对确实会报错(`PanelFingerprintMismatchError`,
  `diff_sequences` 自身的语义,不是新错误路径)——矩阵测试有牙齿,不是形式正确但测不出真分歧的
  空转。派生 P3 票:qs-cgfv(真实 fornax 1m 数据的 research 级对照,不进 hermetic CI)、qs-rueg
  (跑批中发现的、与本票无关的 `test_dryrun_book_suite.py` `_CACHE_PRESENT` 粗粒度判定问题)。
- **验证**:`uv run pytest tests/data tests/experiment tests/papertrack -q`(1321 passed / 9
  skipped,干净跑批下无失败)+ 全量 `uv run pytest -q`(4185 passed;唯一一个失败项是上述
  `test_dryrun_book_suite.py` 的既有缓存粗粒度问题,由全量跑批期间某个无关用例把
  `.baseline_cache` 写成部分归档触发,与本票新增文件无关联——已单独记录为 qs-rueg,零 `src/`
  改动)+ ruff check/format + `mypy src`(451 files 全绿,需 `--extra web`)+ `lint-imports`
  (8 kept / 0 broken)全绿。
