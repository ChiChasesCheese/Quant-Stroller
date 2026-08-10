## 2026-08-10 · CN 公开取数口 + 删 14 处 layer-gate 规避 + 白名单 6→0(qs-e1nu.7,#665)

- **修复(规避)**:`tests/data/test_layer_discipline.py` 的 raw-marker 扫描按**字符串常量**匹配,
  于是 `_CN_ENV = "CN_" + "DATASET"` 把 `CN_DATASET` 拆成两个常量,谁都不命中——闸门变绿,
  访问原样。全仓 **16 处**这么拆 env key,其中 **14 处**折出来的是 `RAW_MARKERS` 里的
  `CN_DATASET`,才是真正规避了闸门(13 个 pod 文件的 `_CN_ENV` + `research/cn_industry_st_e2e.py`
  的 `_CN_ROOT_ENV`);podH:100 / podK:100 的 `"FORNAX_" + "DATASET"` 也是拆的,但 `FORNAX_DATASET`
  从来不在 `RAW_MARKERS` 里,**从来不是命中**——上一版这里写 16 是把两件事加在了一起。
  **今天 14 处全为 0**(用同一把扫描器跑 `origin/main` 得 14,跑本分支得 0)。
- **守卫加固**:`test_no_split_marker_evasion` 从「只折两段相加」改成**递归常量折叠**:任意深度
  `+` 链、`join` / `%` / `.format` / f-string、`Path(a) / b` / `os.path.join` / `os.sep`、
  `bytes.decode`、字面量切片、`chr`、以及**单次赋值的字面量名**(变量中转)。18 种绕法的命中表
  **4/18 → 18/18**(旧版连 `"CN" + "_" + "DATASET"` 都漏——外层 `BinOp.left` 是 `BinOp` 而不是
  `Constant`,整个节点被跳过)。同时加了正/负对照:`ASSEMBLY_FORMS` 十五种拼法必须全被抓,
  `RUNTIME_EXPRESSIONS` 四种普通代码必须全不报。**它抓不到什么写在 docstring 里**——只在运行期
  才存在的值(`os.environ["HOME"] + "/dataset"`、从数据文件读、base64)照样过;这道闸挡的是手滑
  复发和懒得绕,不是有意规避。豁免集与常量扫描对齐(`src/quant/data/**` + `DATA_LAYER_TOOLS`),
  否则数据层自己的诚实路径会被它报出来。
- **新增**:`quant.data.cn_ashare` 的公开取数口——`cn_root()` / `cn_archive_root()`(env key 只在
  这两处读)、`cn_index_components()` / `cn_pit_universe()`(PIT 成分长表与 date×code 掩码)、
  `cn_index_close()`、`cn_iter_price_frames()` / `cn_price_frames()` / `cn_price_panels()` /
  `cn_adjusted_close()`(`close*factor`、丢 `paused` 行、UTC 索引)、`cn_axis()` /
  `cn_axis_shards()` / `cn_axis_available()`(mtss / billboard / locked_shares / call_auction /
  margin / holder_num / fin_forecast / industry_pit / is_st / valuation / fin_indicator 十一条
  参考轴,一张表代替十六处手写路径)。`cn_axis_shards` 保留 podJ 需要的**分片流式 + 列裁剪**:
  call_auction 是 11 分片 1052 万行,一次性 concat 会把研究机打爆。`cn_mtss` / `cn_billboard` /
  `cn_fin_forecast` 改为委托 `cn_axis`,不留第二份实现。
- **变更**:20 个文件改走公开口(13 个 pod 文件 + 7 个 e2e 脚本)。原则是**只把路径解析和公共变换
  搬走,pod 自己的那几行原样留下**——podI 的 `at_limit` /流动性中位数、podF2 的 money→amount→
  volume 偏好、podB 的 `factor` 缺省与 volume/money 回退,都还在 pod 里,因为它们本来就不共用。
- **收缩**:`LEGACY_RAW_READERS` **6 → 0**(空集)。那六个 e2e 脚本各自只有**一处** marker——
  就是那行 archive-root 表达式;换成 `cn_root()` / `cn_archive_root()` 后解析到同一目录。
  `cn_ashare_smoke_e2e` / `cn_factors_e2e` 顺带把 `daily/price`、`daily/valuation`、
  `financials/indicator.parquet` 三条子路径也收进访问口,所以整个 `research/` 现在零手写 raw 路径。
- **验证(数值不变是硬判据,不是形容词)**:
  - `tests/probes/test_qs_e1nu_7.py`(32 条)把**每个旧 loader 的函数体逐字钉在测试里**,在带
    停牌行、缺 `money` 列、缺整份 parquet、多指数成分重叠的合成 jqdata 树上与新访问口
    `assert_frame_equal(check_exact=True)`。「逐字」是可核的:AST 归一化(去 docstring、模块全局
    换参数名、丢 `print`)后,13 个 `legacy_*` 里 **12 个与 `origin/main` 上 17 个 pod 函数逐一
    相等**(`legacy_pit_universe_single` 一个人对上 podF/podF2/podI/podJ/podL 五份);第 13 个
    (smoke e2e)多**一处已声明的偏离**——把 `print` 消费掉的 `fac_lo`/`fac_hi` 改成返回值,写在
    它自己的 docstring 里。**上一版有一处未披露的删改**:`legacy_pit_universe_union` 少了 podD 的
    `comp["code"].map(_norm_code)`。现已加回,并且「它在成分文件上是恒等」不再是注释而是断言
    (`test_pod_d_norm_code_is_the_identity_on_component_files`,真档案上的计数进收据)。
  - 新钉五处上一版漏掉的:**podB 的长表**(`cn_index_components` vs `_load_components`,断言行数
    ——`pivot_table` 会把重复行折成同值,去重只在长表行数上可见,所以第 113 行那句
    "the union must de-duplicate" 之前是空头支票);**podK 的取数规则**(见下);**流式缝**
    (`cn_iter_price_frames` 拉一次只读一个文件,数 `read_parquet` 调用次数);**smoke e2e 的
    factor 区间**(本轮唯一动了算术、不只是 I/O 的改写);**「有 parquet 但缺必需列」**(旧
    fixture 只有「整份文件都没有」和「缺可选列 money」两种,必需列缺席这条契约从没被验过)。
  - 变异测试:删去重 / 丢 `dtype=float` / 脏值改成 coerce / 让迭代器变 eager / 把折叠退回两段 /
    去掉字面量环境 / 丢掉 `fields` 面板 / `need` 忘掉 adjust 列 / 让成分码变裸码——**9 条改坏
    9 条被杀**。头两条在上一版是存活的;`need` 那条在补「有 parquet 但缺必需列」的档案之前也
    存活,说明那个形状原来根本没被验过。
  - fornax 真实档案(5511 只 / 2005-2026)上重跑等价性:**验证脚本本身进仓**
    (`research/qs_e1nu7_fornax_equivalence.py`),它一边放 `main` 上的 loader 原文、一边**导入
    本分支 pod 模块真身**来调,比的是交付代码路径与替换它的代码路径,而不是数据层的两种复述。
    收据 `research/logs/qs_e1nu7_fornax_equivalence.json`:**16 条全 equal**,并带 provenance
    (时间 / host=fornax / python 3.12.13 / pandas 2.3.3 / numpy 2.4.6 / pyarrow 24.0.0 /
    archive root)与**八个被认证文件的 sha256**——自报的 commit 没法核,内容哈希可以。
    (顺带:第一次跑出来的收据把 commit 写成了 `bb0e2b80 "ignore nested framework repo quant/"`
    ——纯目录部署没有 `.git`,`git` 一路往上找到了别人的仓;已改成只在 toplevel 就是本仓时才信
    git,否则退回 env 并在 `commit_source` 里讲明。)
    关键数字:podB 长表 332,886 行(去重前 345,560,**去重真的动了 12,674 行**)/ 3557 码;
    `_norm_code` 在 3557 个成分码上**恒等**(0 例外);podD (close, money) 双 [5215, 2006],
    列普查 `money_and_factor=2006, money_no_factor=0`——**「有 money 没 factor」在真档案上是 0
    个**,所以列判据那次合并确实动不了任何名字;podI zz1000 [2831, 2781] / nan 5,138,308 /
    at_limit 194,884、hs300 [5138, 939] / nan 3,326,664 / at_limit 81,726(与旧收据逐位相同);
    podJ 2782 份帧 0 处不等、七张面板 [5215, 2782];call_auction 11 分片 10,523,038 行;
    000300 收盘 `close_dtype=float64`、`n_non_numeric=0`,所以 podK 的 coerce 与新口的 raise
    在它跑过的每一个字节上同值。上一版收据是 PR 首个 commit 时代的产物,此后
    `cn_adjusted_close` 从两次调用合并成一次(turnover 那路的列判据从 `{date,paused,money}` 变成
    `{date,paused,close,factor}`),它认证的正是那对面板,所以那张收据已经不作数。
- **内存(更正上一版的说法)**:上一版写「要并排持有帧的调用方(podB/podI/podJ/podF2)显式调
  `cn_price_frames` 自己付这个代价」——**只有 podJ 在 `main` 上本来就并排持有**;podB /
  podI / podF2 / `cn_ashare_smoke_e2e` / `lot_feasibility` 在 `main` 上都是**一次一份**,是本 PR
  把它们改成了 O(n) 帧全列(podI 的 zz1000 是 2781 只 × ~2831 行 × 十几列,按模块自己的估法
  ~1GB,而且跑在**借来的**机器上)。现已把流式缝 `cn_iter_price_frames` 暴露出来,这五处回到
  一次一份;`cn_ashare_smoke_e2e` 改成一趟 `cn_price_panels(fields=("factor",))` 同时拿到面板和
  factor 区间。podJ 保留 `cn_price_frames`——它的 `_price_panels(frames)` 真的需要并排,而且它
  在 `main` 上就是这样。
- **行为变更(不是等价替换,单独记)**:
  - `research/alpha_zoo_e2e.py` 原本是 `Path(os.path.expanduser("~/dataset"))`——**硬编码、不看
    env**;现在是 `cn_archive_root()`——**读 `FORNAX_DATASET`**。实测 `FORNAX_DATASET=/mnt/other`
    时 main 仍解析 `~/dataset/stock_data/us`、本分支变 `/mnt/other/stock_data/us`。语义从「硬编码」
    变成「env 可覆盖」,这是改进,但它不属于「一行根路径替换、逐字节等价」那一类。
  - `cn_index_close()` 沿用 podH 的 `to_numpy(dtype=float)`:close 有脏值时**抛异常**;podK 原来
    是 `pd.to_numeric(errors="coerce")`(脏值→NaN)。对指数点位来说抛出是对的(NaN 会一路漏进
    beta),但对 podK 是行为变更,已钉在探针里,并在收据里记了真档案的 `close_dtype` 与
    `n_non_numeric`。
  - `cn_root()` 展开字面量 `~`(podK 原本就手工展开)。单向的「静默无数据 → 有数据」,改不动任何
    已交付数字。
- **已知边界**:pod 的 `results_synthetic.json` 与今天重跑的数字对不上,这是**本票之前**就有的
  漂移(`origin/main` 与本分支重跑得到完全相同的数字,而两者都与 committed 不同)——已单独立票
  **qs-qrrd**,不在本 PR 处理。`RAW_MARKERS` 只有五个串,全仓另有 19 处 `os.environ` 里的
  `*DATASET|ARCHIVE|_ROOT|_DIR|_PATH`(`QUANT_CN_EXT_DIR` / `FINRA_ROOT` / `QUANT_FOREX_DIR` /
  `FX_ARCHIVE` / `INSIDER_ROOT` …)不在词表里——既有问题,不在本票。
