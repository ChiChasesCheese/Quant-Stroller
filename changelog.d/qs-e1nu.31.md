## 2026-08-09 · 宏观仓的相对根让每个 Sharpe 跟着 cwd 走(qs-e1nu.31,#666)

- **修复**:`short_rate_series` 建的是 `MacroStore(root="market_data/macro")` —— **相对路径**,
  按进程 cwd 解析,而 `MacroStore.__init__` 会把它 mkdir 出来,`load_macro` 随后发现是空仓就
  **从 vendor 取**。它是 `run_experiment`(`harness.py:640`)的融资费率来源,所以**从仓根以外
  的任何目录跑批 = 静默联网 + 判决数字漂移 + 在别人目录里建树**。qs-e1nu.14(#660)用真 vendor
  实测:从 `/tmp` 跑创建了 `/tmp/market_data/macro/UST3M.csv`(114KB),融资费均值
  `0.005739 → 0.000555`,每条 Sharpe 跟着动。(**这个 0.005739 量在一条 2010-2019 的 B-day
  日历索引上**,2607 天;baseline golden 钉的 `financing/mean_rate_over_panel` 走的是面板自己的
  2516 个交易日,值 `0.005734`。同一条 UST3M、两条索引,差 5.4e-06,引用时要带索引。)
  修后实测:baseline golden 三个 case(`low_vol_long` / `momentum_12_1_ls` / `high_52w_long`)
  从仓根与从临时目录跑,verdict / Sharpe / financing_rate **逐位相同**且与 #660 的 GOLDEN 钉
  一致,vendor 调用数 0/0,临时目录未被污染。
- **变更**:`MacroStore` 的相对 `root` 现在锚在 `PROJECT_ROOT`(AST 计数:仓内 18 个**字面**
  调用点都写着 `"market_data/macro"`,它们说的都是「committed 那个仓」;绝对字面调用点 0 个);
  绝对路径照旧。注意还有 43 个调用点的 root 是**变量**而非字面量 —— `quant macro` /
  `quant macro-ingest` / `scripts/seed_macro_data.py` 的三个 `--root` 默认值就在这一类里,
  grep 字面量看不见它们(所以第三个默认值第一轮被漏掉了)。建仓对象**不再 mkdir** —— 目录推迟到
  写路径(`write` / `record_fetch`)才建,只读调用方(web dataset 列表、offline 的短端利率)不会
  因为「问一句有没有」就在别人的树里留下空目录。
- **`PROJECT_ROOT` 不是无条件 cwd 无关的**:`quant.config._resolve_project_root` 在 pip 安装态
  (`parents[2]` 找不到仓标记)会回落到 `Path.cwd()`。那种宿主上换 cwd 依然拿到空仓 —— 但读已经是
  offline,于是退成 `default` 4% 兜底、标签也如实说 `default`,而不是顶着 `ust3m` 静默重取。
  锚定杀掉的是源码 checkout 里的 footgun,offline 杀掉的是它**静默**的那一半(全宿主)。
- **新增**:`load_macro` / `macro_panel` 的 `offline=` —— 只服务仓里已有的,不建 source、
  不取 gap、也**不记 fetch envelope**(记了会把没取过的窗口标成已覆盖)。判决路径要的就是
  这个模式:一个「可能被 vendor 应答、也可能没有」的数字不可复现。同时给
  `short_rate_series` 加 `store=` / `allow_network=`,默认 offline。
- **变更**:`source` 标签在 `short_rate_series` 这一层能区分缓存与网络。此前无论缓存命中还是
  联网重取都返回 `"ust3m"`(它标的是哪条**序列**应答,不是从哪个**仓**读),
  `assert source == "ust3m"` 这类守卫在重取时照样绿 —— #660 只能靠「数字动了而标签没动」反推。
  vendor 应答现在标 `"ust3m:network"`,且只有显式 `allow_network=True` 才可能发生。
  **`allow_network=` 没有生产调用方**,它存在是为了让缓存臂有个可对照的网络臂(否则「能区分」
  是句不可测的话);对 committed 仓它还是**惰性**的 —— 该仓记的 fetch envelope 是
  1970-01-01..2037-02-27,仓里任何调用方建得出的索引都落在里面,`_gaps` 恒空 ⇒ 即使传
  `allow_network=True` 也不会真取,标签仍是 `ust3m`。只有 envelope 盖不住窗口的仓(实践中=手工
  造的空仓)才走得到 `ust3m:network`。
- **文档**:`quant macro` / `quant macro-ingest` / `scripts/seed_macro_data.py` 三处 `--root` 的
  help 补上「相对路径锚在**仓根**而非 cwd」——语义变了,help 原文(`Macro CSV store root`)不变
  就等于没说。后两者是**写**路径(`load_macro` → `store.write` / `record_fetch`),故额外点名
  `--root scratch` 会往 `<repo>/scratch` 写。**故意不把 `scratch/` 加进 `.gitignore`**:根
  `.gitignore` 现在只有 `notebooks/_scratch/` 与 `/SCRATCH.md`,加一条等于默许往仓里写并把它藏起来;
  留着不忽略,`git status` 会当场喊出来,这正是想要的显眼。
- **新增**:`tests/probes/test_qs_e1nu_31.py`(ADR-0012)—— 六条主张 + 四条阳性对照,零联网
  (vendor 缝换计数桩 + socket 守卫,「零联网」是数出来的不是承诺的)。红态提交 `dbb3a9cb` 当时
  是五条主张 + 四条对照;`test_run_experiment_is_cwd_invariant_and_offline`(端到端那条)是绿态
  补的,它对 main 的 src 同样红。红态实测:11 红 / 25 绿 → 修后 36 全绿(同一 scope)。另有
  `tests/macro/` 的契约测试(相对根锚定 / 建仓不碰盘 / offline 三态)。
- **已知未修**:`run_experiment` 把这个标签**丢掉**(`harness.py:640` 的
  `_rate, _ = short_rate_series(...)`),ledger 的 `financing_source` 一律记 `"explicit"`,分不出
  「真曲线」与「4% 兜底」。更强的事实:`financing_charge()` 是 `FinancingCharge` 的唯一构造点,
  只硬编码产出 `"self-financing"` / `"default"` / `"explicit"` 三个值 ⇒ `FinancingCharge.source`
  类型注释里那个 `"ust3m"` **全仓不可达**。所以验收判据第二条只在 `short_rate_series` 这条缝上
  达成,**尚未接到 verdict/ledger 路径** —— 另立 qs-e1nu.33,因为接通它要 regold
  `test_baseline_golden.py` 的三个 `financing_source` 钉,改 golden 钉的语义该带自己的 regold
  证据单独走一条 PR。
- **未在本 PR 修的同族问题**(均已立票,非本 PR 引入):qs-i8p3 —— `rates.py:91` 的 `.ffill()`
  把最后一个已知值推满窗口,于是**尾部截断是静默的**:`covered` 仍算 1.0、标签仍是干净的
  `ust3m`。本轮独立复现(committed 仓拷到 tmp 后按季逐点截尾,同一条 IDX,零联网):16 个截点
  全部 `covered=1.0` / `source='ust3m'`,而均值落在 `0.000344`~`0.001745`,对诚实值 `0.005739`
  是 3~17 倍的漂移 —— 标签一动不动。(票里记的 `0.000458` 对应复审当时那个截点,截点日期未记录,
  故此处引自己复现的区间。)缺失 / 损坏 / 空仓 / 头部缺口都诚实标 `default` 或
  `ust3m+default(50%)`,只有尾部这条腿哑。qs-z040 —— 同一个相对根 footgun 还有
  `FactorReturnStore` / `SentimentStore` / `CsvBarStore` 三份,最后一个在 `research/` 有 33 个
  相对调用点,而它是 **bar 仓**,换仓拿到的不是「没数据」而是「另一份数据」。
