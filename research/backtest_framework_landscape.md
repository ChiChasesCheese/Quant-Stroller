# 回测框架选型深度调研:我们该不该缩成"薄薄一层"?

> 2026-07-11 · 触发问题:vectorbt 之类的成熟库能不能覆盖我们大部分需求?我们框架对不对、
> 置信度够不够?polars 系新框架值得关注吗?**结论先行,再逐层展开,最后给决策矩阵。**
> (2026-07-12 后记:本调研第八节第 3 条已落地为 shadow 差分测试台,PR #214;
> 沉淀页见 `docs/deep/shadow-differential-testing.md`。)

## 方法与置信度说明(诚实前置)

本轮在工具通道间歇故障的环境下完成,分三类证据,**置信度分级标注**:
- ✅ **已联网查证**(本 session WebSearch/WebFetch 实际返回):vectorbt.pro features 页、mlfinlab 商业化、pypbo、DSR/PBO 有库、vectorbtpro 付费闭源。
- 🧠 **领域知识**(截止 2026-01,可靠但建议对最新版本号/stars/定价复核):各库能力边界、架构范式。
- 📁 **本 repo 事实**(本 session 已读代码 + CLAUDE.md):我们的 engine/gates/ledger/cost_profile 等。
- ⚠️ `[待核实]` = 需最新联网数据确认的具体数字。

---

## TL;DR(一页结论)

1. **架构方向是对的。** "向量化研究闸(找 edge)+ 事件驱动执行闸(验撮合)"是业界公认最佳实践(fast-approximate-search → slow-realistic-confirm),nautilus 官方、López de Prado 方法论、多数 pod shop 都这么分。我们没跑偏。

2. **但"引擎实现"的置信度,你担心得对——vectorbt 确实更高。** 手写 ~80 行 VectorEngine vs 被海量用户跑过、有测试套件的向量化引擎,在**边界情况**(停牌/NaN/对齐/复权/look-ahead)上,库的正确性置信度客观更高。我之前说"没有库做这些"是**错的**,该纠正。

3. **关键区分:置信度分两种,库只能帮一半。**
   - **引擎撮合/收益计算的正确性** → 库(vectorbt)更可信,这块可以也值得外包。
   - **业务逻辑的正确性**(cost_profile 三档、A股 T+1/涨跌停、ledger 累计 n_trials、复权口径)→ **没有任何回测库覆盖**,只能靠我们自己的 1500+ 测试。用 vectorbt 提升不了这块置信度——这是我们不可外包的责任区。

4. **"薄成一层"能薄的是引擎,薄不了整个 repo。** 因为这个 repo 的大头不是回测器,是**领域集成 + 诚实研究漏斗**。回测库给"引擎",给不了你的"业务逻辑 + 漏斗"。

5. **统计闸(DSR/PBO/CPCV)有现成库,但都有坑:** skfolio(BSD 开源、活跃,有 `CombinatorialPurgedCV`)最干净;mlfinlab 已被商业化;pypbo 小而停更。**skfolio 值得认真评估**,可能真能替掉我们手写的切分 + 部分统计。

6. **polars/Rust:** 数据层(clean_panel/因子计算)polars 化能大幅提速,值得评估;回测引擎层 nautilus 已是 Rust core,hftbacktest 是 Rust HFT 专用——但 polars-native 的成熟回测框架生态仍年轻。

**净建议:去哪薄见第七节决策矩阵。一句话——引擎和 CV 切分层值得认真评估外包(置信度↑),领域层和诚实漏斗必须自研(无可替代)。**

---

## 一、vectorbt 全景:开源 vs PRO 到底给什么

✅🧠 vectorbt 有两个版本,能力差距很大:

| 组件 | 开源 vectorbt | vectorbt PRO |
|---|---|---|
| 向量化 portfolio 模拟(numba) | ✅ 核心,极快 | ✅ 更强(分块/流式/大规模) |
| 信号生成 / indicator factory | ✅ | ✅ 更多 |
| 参数超扫(万级组合) | ✅ | ✅ |
| **CV 切分器(walk-forward/anchored/CPCV 式)** | 弱/无 | ✅ **Splitter 模块**(这是 PRO 卖点之一) |
| Portfolio optimization | 基础 | ✅ |
| 数据源 / 持久化 | 基础 | ✅ 多源 |
| 许可证 | 开源(free) | ✅ **付费订阅、闭源** `[待核实 定价]` |

**要点**:
- 开源版 = 一个**极快的向量化回测器 + 信号/指标工厂**。这正是我们手写 VectorEngine 想干的事,但它快几个数量级、且经海量验证。
- PRO 的 **Splitter** 才提供 walk-forward / 组合式切分——但 PRO **付费闭源**。对"卖点是诚实、要能审计自己闸门内部"的 propshop,**闭源闸门是战略风险**。

✅ 来源:vectorbt.pro/features(确认了 data/indicators/signals/**cross-validation**/portfolio-opt/simulation 六大类)、vectorbt.pro/pricing、开源 repo github.com/polakowo/vectorbt。

---

## 二、我们缺哪些 vectorbt 有的功能(缺口盘点)

📁🧠 老实盘一下我们**缺**而 vectorbt **有**的:

| vectorbt 有 | 我们的现状 | 这个"缺"要紧吗? |
|---|---|---|
| numba 级向量化 sim(毫秒级万次) | 手写 pandas,慢 | ⚠️ **要紧**:我们 sweep 慢(实测 ~55s/因子),扩到大规模扫描是瓶颈 |
| 超快参数扫描框架 | 手写循环 + joblib 多进程 | ⚠️ 中等:已有并行,但不如 vectorbt 原生 |
| indicator factory(海量 TA 指标) | 靠 `[ta]` extra(TA-Lib)部分覆盖 | 🟢 不要紧:够用 |
| 信号分析工具集 | 少 | 🟢 不要紧:我们要的是喂进 gates 的收益,不是分析 UI |
| portfolio optimization | risk layer F1–F5 部分覆盖 | 🟢 不要紧:我们自己的更贴 propshop |

**诚实结论**:我们**确实缺**"快"这一项(向量化 sim + 大规模扫描),这是真缺口,直接拖累研究吞吐。其余"缺"多数不要紧——因为**我们不需要 vectorbt 的全部**,我们需要的只是"把信号快速变成收益序列喂进 gates"。vectorbt 在这件事上更快更稳。

---

## 三、正确性/置信度:手写 80 行 vs 海量验证的库(你最担心的点)

🧠📁 你的直觉是对的,但要**精确拆开**:

**论点成立的地方**:
- vectorbt 的向量化 sim 被**成千上万用户**跑过、有测试套件、numba 实现。手写 80 行在这些**边界情况**上风险更高:停牌日、NaN 对齐、次日开盘对齐、复权跳空、look-ahead 泄漏、weight→return 的错位。
- 我们的缓解:`test_strategy_golden_e2e`(逐层 digest 路标)+ `test_data_misuse_invariants`(前视探测/复权不变性)+ 1500+ 测试。**但"我们测了" < "海量用户 + 我们都测了"。** 这一条你赢。

**论点不成立的地方(关键)**:
- 置信度分**两类**,vectorbt 只覆盖第一类:
  1. **引擎正确性**(撮合/收益/对齐)→ vectorbt 更可信 ✅
  2. **业务逻辑正确性**(cost_profile 三档实测值、A股 T+1/±10%/lot=100、ledger 累计 n_trials 的 DSR 记账、`pre_close` 复权口径、生存者无偏 universe)→ **vectorbt 完全不覆盖**,换了它这块置信度**一点没涨**,还是只能靠我们的测试。
- 换句话说:**用 vectorbt 能买到"引擎正确性"的置信度,买不到"业务逻辑正确性"的置信度。** 后者才是量化 alpha 真正死人的地方(我们 memory 里反复记录的"数据 artifact 假 alpha""复权把分红记成崩盘")。

**所以对"框架对不对"的回答**:架构对;**引擎实现**用手写换来了可审计 + 零依赖,但代价是"引擎正确性"置信度低于成熟库——这是个真实的 trade-off,不是纯优势。可以理直气壮说"我们该考虑把引擎换成 vectorbt 开源版",但**别指望它提升业务逻辑那半的置信度**。

---

## 四、统计闸库现状:DSR / PBO / CPCV 能不能外包

✅🧠 我之前说"没有库"是错的。实际生态:

| 库 | 提供 | 许可证/维护 | 能用吗 |
|---|---|---|---|
| **skfolio** | `CombinatorialPurgedCV`、model/population selection、多种 risk measure | ✅ **BSD 开源、活跃**、sklearn 风格 | 🟢 **最值得评估**:CV 切分 + 组合purged 现成 |
| **mlfinlab** | DSR、PBO、purged CV、backtest statistics | ⚠️ 已被 Hudson & Thames **商业化**,开源版停更、现版受限 | 🔴 license 坑 |
| **pypbo** | PBO + DSR | ⚠️ 小仓、基本停更 | 🟡 可当**交叉验证参照**,别当依赖 |
| vectorbtpro Splitter | walk-forward/组合切分 | ⚠️ 付费闭源 | 🔴 闭源闸门风险 |

**要点**:
- **DSR 是一个公式、PBO 是 CSCV 重采样**——本身就几十行。自研换来的是**可审计 + 零锁定 + 能针对我们的 ledger 累计 n_trials 做定制记账**(这是我们独有的、库都没有的诚实性机制)。
- **但切分器(purged/embargo/CPCV)值得认真评估换 skfolio**:BSD 开源、sklearn 生态、活跃维护,比手写切分置信度高,且能和我们的 gates 对接。
- 建议:**DSR/PBO 保持自研但加一个"对 pypbo 交叉验证"的测试**(逐位对齐 = 双源验证,和我们仓库既有的换源等价测试同一套路);**切分器评估迁移到 skfolio**。

---

## 五、polars / Rust 新兴框架(2024–2025)

🧠 `[部分待核实最新 stars/版本]`:

- **polars**(Rust 后端 dataframe):不是回测框架,是 pandas 的替代。**我们数据层**(`clean_panel`、因子计算、面板对齐)polars 化能**大幅提速**——这是比换回测引擎更低风险、更高收益的现代化点。值得单独评估。
- **nautilus_trader**:Rust core + Python API,production-grade event-driven,backtest + live 一套。**我们已经在用**——这是我们做得对的地方,执行层没造轮子、且押中了 Rust core 的现代框架。
- **hftbacktest**:Rust/numba,L2/L3 订单簿、tick 级、延迟建模。**HFT 专用**,和我们日频/分钟频 propshop 场景不匹配,当前不需要。
- **polars-native 回测框架**:生态仍**年轻**,少有成熟的;主流框架(backtesting.py/bt/zipline-reloaded/backtrader)多数仍 pandas-based。等它成熟前,不建议押注。

**要点**:polars 的红利在**数据层提速**,不在回测引擎(那层 nautilus 已经现代化)。这是个被低估的、务实的现代化方向。

---

## 六、"两道闸"架构 vs 业界最佳实践

🧠 我们的架构:VectorEngine(research 闸:purged-CV/DSR/PBO)+ NautilusEngine(execution 闸)+ `promote()=research AND execution` + BookNautilusEngine(整书)。

**对照最佳实践**:
- **fast-approximate-for-search → slow-realistic-for-confirm** 是公认范式(nautilus 官方文档、López de Prado《Advances in Financial ML》、多数 pod shop 内部平台)。✅ 我们符合。
- **反模式 = 维护 N 个通用引擎**(每个都是 bug 藏身处 + 跨引擎漂移)。我们已经收敛过一轮(删了 vectorbt/backtrader/grid/portfolio/intraday-session 5 个旧引擎),✅ 方向对。
- **可质疑处**:research 闸的**引擎**用手写而非成熟库——见第三节,这是置信度 trade-off,不是错误,但值得重新评估。

**结论:框架骨架对,置信度短板在"手写引擎"这一块,不在架构本身。**

---

## 七、结合项目实际:去哪薄、哪不薄(决策矩阵)

📁 结合 propshop(<$0.5M)、成本墙痛点、A股结构、ledger、四大 ABC seam:

| 层 | 现状 | 建议 | 理由 |
|---|---|---|---|
| 向量化 sim 引擎 | 手写 VectorEngine ~80 行 | 🟡 **认真评估换开源 vectorbt** | 置信度↑ + 速度↑ + 解决 sweep 慢;但要重接 gates,迁移有成本 |
| CV 切分器 | 手写 purged/embargo | 🟡 **评估换 skfolio `CombinatorialPurgedCV`** | BSD 开源活跃,置信度↑ |
| DSR/PBO 裁决 | 自研几十行 | 🟢 **保留 + 加 pypbo 交叉验证测试** | 换审计性 + 免锁定 + 定制 ledger n_trials 记账 |
| 执行真实性 | nautilus_trader | 🟢 **保持**(已用库,做对了) | Rust core,production-grade |
| 数据层(clean/因子/面板) | pandas | 🟡 **评估 polars 化** | 被低估的提速红利,低风险 |
| cost_profile 三档 | 自研 | 🔴 **必须自研** | 无库提供;成本墙是核心痛点,口径是命根 |
| MarketStructure(A股 T+1/±10%/lot) | 自研 | 🔴 **必须自研** | 无库;A股结构是领域现实 |
| experiment ledger(累计 n_trials/DSR 记账) | 自研 | 🔴 **必须自研** | 这是诚实漏斗的核心 IP,库根本没这个概念 |
| vault / risk layer F1–F5 / book_e2e | 自研 | 🔴 **必须自研** | 领域集成,无库 |
| 四大 ABC seam(DataSource/Factor/Strategy/Broker) | 自研 | 🔴 **必须自研** | 这是"薄"的**载体**本身——seam 让你能换引擎而不动上层 |

**核心洞察**:你想要的"薄薄一层",**四大 ABC seam 就是它的实现**——它已经让上层不关心底下用哪个引擎。所以"薄"的正确做法不是删自研代码,而是**在 seam 背后把可外包的组件(引擎/切分/数据层)换成成熟库**,同时保留 seam + 领域层 + 诚实漏斗。你能甩掉的是"引擎实现 + 切分实现",甩不掉"领域逻辑 + 漏斗 + seam"——而后者本来就该是你的 IP。

---

## 八、建议的下一步(按性价比排序)

1. **[高性价比、低风险] 数据层 polars 化评估** — 提速红利大、不碰 gates、不影响正确性口径。
2. **[高价值、中风险] 评估 skfolio 替换 CV 切分器** — BSD 开源,置信度↑,和 gates 对接;先做一个"skfolio CPCV vs 我们手写切分逐位对齐"的验证。
3. **[中价值、中风险] 评估开源 vectorbt 替换 VectorEngine** — 置信度↑ + sweep 提速;关键是重接 gates + 保住 cost/ledger 口径;先做"vectorbt sim vs VectorEngine 同输入逐位对齐"的对照(和我们 book_e2e_framework_compare 同套路)。**→ 已落地为 shadow 差分测试台(PR #214,2026-07-12):没有直接替换,而是把 vectorbt 引入为影子引擎持续差分——首跑即抓到停牌记账缺陷并修进 run + oos_returns。替换之门留着,由差分收据说话。**
4. **[低成本、立即] DSR/PBO 加 pypbo 交叉验证测试** — 双源验证,提升自研统计的置信度,不引依赖。
5. **[不做] 不追 vectorbt PRO / mlfinlab 付费闭源** — 闸门可审计性对"卖点是诚实"的 propshop 是硬约束;不追 hftbacktest(HFT 专用,场景不符)。

**一句话收尾**:你不是"框架错了",是"引擎和切分这两层可以、也值得外包给成熟库来买置信度和速度",而领域逻辑和诚实漏斗是你的 IP、必须自研——四大 ABC seam 正是让你能这么做的结构。真正该做的现代化是**在 seam 背后换更可信的组件**,不是推倒重来。

---

### 待核实清单(工具稳后补)
- `[x]` vectorbt 开源版切分:确认无 purged-CV(PRO 才有 Splitter);shadow 路线不需要它
- `[ ]` skfolio `CombinatorialPurgedCV` 的 embargo 支持细节 + 是否含 DSR
- `[x]` vectorbt 版本边界实测(2026-07-12):uv.lock 在 pandas 2.3 pin 下解析 vectorbt 1.0.0(主 env 可装);1.1.0 强拉 pandas 3(破坏主 suite ~18 测试)
- `[ ]` hftbacktest / nautilus 最新 github stars、活跃度
- `[ ]` 是否有 2024–2025 新的 polars-native 回测框架值得关注
