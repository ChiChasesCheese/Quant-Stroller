## 2026-08-09 · CN 公开取数口 + 删 16 处 layer-gate 规避 + 白名单 6→0(qs-e1nu.7,#665)

- **修复(规避)**:`tests/data/test_layer_discipline.py` 的 raw-marker 扫描按**字符串常量**匹配,
  于是 `_CN_ENV = "CN_" + "DATASET"` 把 `CN_DATASET` 拆成两个常量,谁都不命中——闸门变绿,
  访问原样。全仓 16 处这么写:13 个文件的 `_CN_ENV`(12 个 pod,podI 占两个文件)+ podH/podK 的
  两处 `_FX_ENV` + `research/cn_industry_st_e2e.py` 的 `_CN_ROOT_ENV`。**今天全部为 0**,并新增
  `test_no_split_marker_evasion`:AST 折叠字面量相加后再匹配 marker,下次有人重新发明这招直接红。
  评审提示:bash `grep` 在本机对这些文件给出过不稳定的行数,计数以 `uv run python` 正则为准。
- **新增**:`quant.data.cn_ashare` 的公开取数口——`cn_root()` / `cn_archive_root()`(env key 只在
  这两处读)、`cn_index_components()` / `cn_pit_universe()`(PIT 成分长表与 date×code 掩码)、
  `cn_index_close()`、`cn_price_frames()` / `cn_price_panels()` / `cn_adjusted_close()`
  (`close*factor`、丢 `paused` 行、UTC 索引)、`cn_axis()` / `cn_axis_shards()` /
  `cn_axis_available()`(mtss / billboard / locked_shares / call_auction / margin / holder_num /
  fin_forecast / industry_pit / is_st / valuation / fin_indicator 十一条参考轴,一张表代替十六处
  手写路径)。`cn_axis_shards` 保留 podJ 需要的**分片流式 + 列裁剪**:call_auction 是 11 分片
  1052 万行,一次性 concat 会把研究机打爆。`cn_mtss` / `cn_billboard` / `cn_fin_forecast` 改为
  委托 `cn_axis`,不留第二份实现。
- **变更**:20 个文件改走公开口(12 个 pod + `lot_feasibility.py` + 7 个 e2e 脚本)。原则是
  **只把路径解析和公共变换搬走,pod 自己的那几行原样留下**——podI 的 `at_limit` /流动性中位数、
  podF2 的 money→amount→volume 偏好、podB 的 `factor` 缺省与 volume/money 回退,都还在 pod 里,
  因为它们本来就不共用。
- **收缩**:`LEGACY_RAW_READERS` **6 → 0**(空集)。那六个 e2e 脚本各自只有**一处** marker——
  就是那行 archive-root 表达式;换成 `cn_root()` / `cn_archive_root()` 后解析到同一目录,判决没动。
  `cn_ashare_smoke_e2e` / `cn_factors_e2e` 顺带把 `daily/price`、`daily/valuation`、
  `financials/indicator.parquet` 三条子路径也收进访问口,所以整个 `research/` 现在零手写 raw 路径。
- **验证(数值不变是硬判据,不是形容词)**:
  - `tests/probes/test_qs_e1nu_7.py` 把**每个旧 loader 的函数体逐字钉在测试里**(podB/D/E/F/F2/
    G/I/J 各自的 `_pit_universe` / `_adjusted_close_panel` / `_price_panels` / `_load_billboard`
    …),在带停牌行、缺 `money` 列、缺整份 parquet、多指数成分重叠的合成 jqdata 树上与新访问口
    `assert_frame_equal(check_exact=True)`。24 条,fornax 关机后仍然有效。其中一条查**全仓每个
    `from quant.data.cn_ashare import X` 是否解析得到**——它当场逮到 `top_cn_issuance_e2e.py`
    还在 import 被提升掉的私有 `_root`(ruff 看不见跨模块名,mypy 不跟 `research/`)。
  - fornax 真实档案(5511 只 / 2005-2026)上跑 podI(zz1000 + hs300)与 podJ(zz1000)的
    **端到端面板**(含 PIT ffill 掩码与 dropna 边界),以及 podD 的 (close, money) 对、
    locked_shares 全表、call_auction 全 11 分片、成分并表、000300 指数收盘 —— 全部逐位相等。
    收据:`research/logs/qs_e1nu7_fornax_equivalence.json`。
- **内存**:`cn_price_panels` / `cn_adjusted_close` **边读边成形**(`_iter_price_frames` 逐文件),
  不是先把全部帧收进 dict。2000 名的 CN 横截面全列约 1GB,pod 跑在借来的机器上;老代码本来就是
  一次一份,不能因为收口而悄悄涨十倍。要并排持有帧的调用方(podB/podI/podJ/podF2)显式调
  `cn_price_frames` 自己付这个代价。`optional_fields` 就是为此而设:`money` 这种「有则出、
  没有也不能把该 code 从 close 里踢掉」的列,一趟读完成两个面板。
- **已知边界**:pod 的 `results_synthetic.json` 与今天重跑的数字对不上,这是**本票之前**就有的
  漂移(合成分支不碰任何被改路径;用 `origin/main` 的 podE/podJ 重跑得到与本分支完全相同的数字)。
  没有在本票里刷新它们。
